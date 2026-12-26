"""解析流水线：招标文件包 zip → TRM。

支持两种输入：
- 包级 zip（包N_完整招标文件_*.zip）→ 单包 TRM
- 批次级 zip（含 分标*/包*_完整招标文件_*.zip）→ 多包 TRM
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import classify, docx_utils, extract, normalize, scoring, tender, unpack
from .legacy_word import readable_word
from .trm import TRM, PackageTRM, QuoteSpecSource, SpecDoc

PKG_ZIP_PAT = re.compile(r"(?P<package>包\d+|[A-Z]+\d+-\d+)_完整(?:招标|采购)文件_\d+")
SUB_DIR_PAT = re.compile(r"分标(\d+)([^/]*)")
ECP_IDENTITY_PAT = re.compile(r"(\d{6}-\d{7}-\d{4})、([^/]+?)、(包\d+)(?:/|$)")


def apply_goods_identity(pkg: PackageTRM, source: str, batch_no: str) -> None:
    """按主文件批次精确匹配 ECP 文件名，再用本包行的唯一分标编号补缺。"""
    if not pkg.pkg_no or not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", batch_no):
        return
    rows = [m for m in pkg.materials if m.pkg == pkg.pkg_no]
    codes = {m.sub_no for m in rows if m.sub_no}
    match = re.fullmatch(rf"货物清单_{re.escape(batch_no)}_(.+?)\d{{8}}_\d{{6}}_\d+\.xlsx",
                         os.path.basename(source), re.IGNORECASE)
    if not match or len(codes) != 1:
        return
    code = next(iter(codes))
    # GK 型招标编号与清单中的六位计划批次编号是两套编号。
    # 其他型式（例如文件名内另有“分标044”）不能把计划号当成原分标号。
    plan_code = (re.fullmatch(r"\d{4}-GK\d{3}", batch_no)
                 and not SUB_DIR_PAT.fullmatch(match[1])
                 and re.fullmatch(r"\d{6}-\d{7}-\d{4}", code))
    if not (code.startswith(batch_no + "-") or plan_code):
        return
    if (pkg.sub_no and pkg.sub_no != code) or (pkg.sub_name and pkg.sub_name != match[1]):
        return
    if not pkg.sub_no or not pkg.sub_name:
        pkg.sub_no = code
        pkg.sub_name = match[1]
        pkg.identity_source = source + '；分标名称取自清单文件名，编号取自本包清单行'


def _spec_volumes(docs: list[SpecDoc], archives: list[str]) -> list[SpecDoc]:
    """同号封面只保留正文。RAR 内独立的产品分册不可被同号分册覆盖。"""
    groups: dict[str, list[SpecDoc]] = {}
    for sd in docs:
        groups.setdefault(sd.spec_id or sd.source, []).append(sd)
    selected = []
    for group in groups.values():
        bodies = [s for s in group if not s.reference_only and (s.param_rows or s.n_paragraphs > 10)]
        if len(bodies) > 1 and any(all(s.source.startswith(prefix) for s in bodies)
                                   for prefix in archives):
            selected.extend(bodies)
        else:
            selected.append(max(group, key=lambda s: (
                not s.reference_only, len(s.param_rows), s.n_paragraphs)))
    return selected


def parse_package_dir(root: str, files: list[str], trm: TRM,
                      sub_no: str = "", sub_name: str = "", pkg_no: str = "",
                      archive_errors: Optional[dict[str, str]] = None) -> None:
    """解析一个"包"目录（已解压），结果写入 trm。"""
    manifest = classify.build_manifest(root, files)
    pkg = PackageTRM(sub_no=sub_no, sub_name=sub_name, pkg_no=pkg_no)

    def original(category, label):
        paths = manifest.by_category.get(category, [])
        if paths:
            pkg.sources[category] = paths
        choices = tender.unique_sources(root, paths)
        if len(choices) > 1:
            pkg.conflicts.append(f"{label}存在多个不同版本，请核对原件并保留适用版本")
            return None
        return choices[0] if choices else None

    main_rel = original(classify.MAIN_DOC, "采购主文件")
    if main_rel:
        identities = {(m.group(1), m.group(2), m.group(3)) for m in ECP_IDENTITY_PAT.finditer(main_rel)}
        if len(identities) == 1:
            code, name, number = identities.pop()
            if not pkg_no or pkg_no == number:
                pkg.sub_no, pkg.sub_name, pkg.pkg_no = code, name, number
    if main_rel:
        doc = docx_utils.load(os.path.join(root, main_rel))
        if not trm.batch_name:
            trm.batch_name, trm.batch_no, trm.terminology = extract.extract_batch_info(doc, main_rel)
        if not trm.prenotice:
            trm.prenotice = extract.extract_prenotice(doc)
        if not trm.rejection_rules:
            trm.rejection_rules = extract.extract_rejection_rules(doc)
        if not trm.submission_table:
            trm.submission_table = extract.extract_submission_table(doc)
        if trm.prenotice and trm.key_terms.validity_days is None:
            trm.key_terms = normalize.extract_key_terms(trm.prenotice)
        if not trm.format_blocks:
            trm.format_blocks = extract.extract_format_blocks(doc, docx_utils.split_chapters(doc))
    else:
        trm.warnings.append(f"{pkg_no or root}: 未找到六章主文件")

    ann_rel = original(classify.ANNOUNCEMENT, "公告")
    if ann_rel:
        try:
            ann = docx_utils.load(os.path.join(root, ann_rel))
            if not trm.batch_name:
                trm.batch_name = extract.batch_name_from_doc(ann, limit=120)
            tender.apply_notice(ann, trm, pkg, ann_rel)
        except Exception as exc:
            trm.warnings.append(f"{pkg_no or root}: 招标公告解析失败 {exc}")

    goods_rel = original(classify.GOODS_LIST_XLSX, "货物清单")
    if goods_rel:
        pkg.materials = extract.extract_goods_list(os.path.join(root, goods_rel))
        # 同一张分标清单可能随每个包分发。只按明确的包号选行，不按顺序或物料名推断。
        if re.fullmatch(r"包\d+", pkg.pkg_no) and any(
                re.fullmatch(r"包\d+", row.pkg) for row in pkg.materials):
            if any(not re.fullmatch(r"包\d+", row.pkg) for row in pkg.materials):
                pkg.conflicts.append("货物清单部分行的包号不明确，请核对本包物资")
            pkg.materials = [row for row in pkg.materials if row.pkg == pkg.pkg_no]
            if not pkg.materials:
                pkg.conflicts.append(f"货物清单未找到{pkg.pkg_no}的物资行，请核对包号")
        apply_goods_identity(pkg, goods_rel, trm.batch_no)

    qual_rel = manifest.first(classify.QUAL_PERF_XLSX)
    if qual_rel:
        all_rows = extract.extract_qualification(os.path.join(root, qual_rel))
        # 附件为全批次资质业绩一览表：按本包分标过滤；无法定位分标时保留全部
        key = pkg.sub_no + pkg.sub_name
        mine = [q for q in all_rows if key and (
            key in q.sub_name or (pkg.sub_name and pkg.sub_name in q.sub_name))]
        pkg.qualification = mine if mine else all_rows

    demand_rel = original(classify.SERVICE_DEMAND_XLSX, "需求一览表")
    if demand_rel and pkg.pkg_no:
        rec = extract.extract_service_demand(os.path.join(root, demand_rel), pkg.pkg_no,
                                             sub_no=pkg.sub_no, sub_name=pkg.sub_name)
        if rec:
            extract.apply_service_demand(pkg, rec, trm)
            pkg.identity_source = demand_rel + "；包号=" + pkg.pkg_no
        else:
            trm.warnings.append(f"{pkg_no}: 需求一览表中未找到本包行")

    if main_rel:
        tender.apply_document(doc, trm, pkg)
    quote_spec = None
    if pkg.identity_source.endswith("邀请函附件分标及分包表"):
        sheets = manifest.by_category.get(classify.PRICE_SHEET, [])
        pkg.sources[classify.PRICE_SHEET] = sheets
        sources = tender.unique_sources(root, sheets)
        for rel in sources:
            if rel.lower().endswith(".xlsx"):
                try:
                    candidate = tender.apply_quote(Path(root) / rel, pkg, trm.batch_name, rel)
                    if len(sources) == 1:
                        quote_spec = candidate
                except Exception:
                    trm.warnings.append("报价明细表无法读取，请核对物资清单")
    indexed = []
    for sc_rel in tender.unique_sources(root, manifest.by_category.get(classify.SCORING, [])):
        full = os.path.join(root, sc_rel)
        if sc_rel.lower().endswith((".xlsx", ".xls")):
            sheets = scoring.indexed_templates(full, sc_rel, pkg)
            if sheets is not None:
                indexed.extend(sheets)
                continue
            tpl = scoring.parse_xlsx(full, sc_rel)
        else:
            tpl = scoring.parse_docx_name_only(sc_rel)
        if tpl and not any(t.name == tpl.name for t in trm.scoring_templates):
            trm.scoring_templates.append(tpl)

    if pkg.scoring_ref.indexed:
        for kind in ("tech", "biz"):
            hits = [t for t in indexed if t.kind == kind]
            if len(hits) == 1:
                tpl = hits[0]
                setattr(pkg.scoring_ref, kind + "_template", tpl.name)
                if not any(t.name == tpl.name for t in trm.scoring_templates):
                    trm.scoring_templates.append(tpl)
            else:
                trm.warnings.append(f"{pkg.pkg_no} 详评细则未唯一匹配，请核对绩效适用性和分标")
    for path, reason in (archive_errors or {}).items():
        pkg.conflicts.append(f"技术规范附件 {Path(path).name}：{reason}")
    with tempfile.TemporaryDirectory(prefix="jb-spec-") as scratch:
        _parse_specs(root, files, manifest, pkg, quote_spec, trm, scratch)
    trm.packages.append(pkg)


def _parse_specs(root: str, files: list[str], manifest: classify.Manifest, pkg: PackageTRM,
                 quote_spec: Optional[QuoteSpecSource], trm: TRM, scratch: str) -> None:
    """转换副本只在本次解析期间存在，核对及生成时再从原始附件回读。"""
    originals = manifest.by_category.get(classify.SPEC_DOC, [])
    archives = [f[:-4] + "/" for f in files if f.lower().endswith(".rar") and "技术规范" in f]
    if originals:
        pkg.sources[classify.SPEC_DOC] = originals
    spec_sources = tender.unique_sources(root, originals)
    readable = {}
    for spec_rel in spec_sources:
        try:
            path = readable_word(Path(root) / spec_rel, scratch)
        except (ValueError, OSError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "无法打开旧版 Word 文件"
            pkg.conflicts.append(f"技术规范 {Path(spec_rel).name}：{reason}")
            continue
        readable[spec_rel] = path
        sd = extract.extract_spec(str(path), spec_rel)
        in_rar = any(spec_rel.startswith(prefix) for prefix in archives)
        if in_rar and (not sd or sd.reference_only or not (sd.param_rows or sd.n_paragraphs > 10)):
            pkg.conflicts.append(f"RAR 内的规范 {Path(spec_rel).name} 未能读取正文，请核对该分册")
        if sd and (sd.reference_only or sd.spec_id or sd.param_rows or sd.n_paragraphs > 10):
            pkg.spec_docs.append(sd)
    if (quote_spec and not pkg.conflicts and spec_sources and len(pkg.spec_docs) == len(spec_sources)
            and all(sd.reference_only for sd in pkg.spec_docs)):
        tender.reference_details(root, pkg.spec_docs, pkg.project_name, quote_spec)
        pkg.quote_spec = quote_spec
    pkg.spec_docs = _spec_volumes(pkg.spec_docs, archives)
    # 需求表项目名称与规范正文/文件名匹配时，隔离混入的其他项目封面。
    if pkg.project_name:
        matched = [sd for sd in pkg.spec_docs if pkg.project_name in sd.source
                   or pkg.project_name in sd.title]
        if matched:
            covers = []
            for sd in pkg.spec_docs:
                if sd in matched or sd.n_paragraphs > 20 or sd.param_rows:
                    continue
                source_doc = docx_utils.load(str(readable[sd.source]))
                names = [p.text.split('：', 1)[1].strip() for p in source_doc.paragraphs
                         if p.text.strip().startswith('项目名称：')]
                if names and all(name and name != pkg.project_name for name in names):
                    covers.append(sd)
            for sd in covers:
                trm.warnings.append(f"{pkg.pkg_no}: 排除与需求清单项目名称不一致的规范文件：{sd.source}")
            # 通用技术正文可能没有项目名，不能仅凭名称不匹配就丢弃。
            pkg.spec_docs = [sd for sd in pkg.spec_docs if sd not in covers]

    if any(not sd.reference_only and (sd.param_rows or sd.n_paragraphs > 10)
           for sd in pkg.spec_docs):
        pkg.spec_docs = [sd for sd in pkg.spec_docs if not sd.reference_only]


def _package_dirs(files: list[str]) -> dict[str, list[str]]:
    """解析与回读原件必须以同一层嵌套 ZIP 为包边界。"""
    pkg_dirs = {}
    for f in files:
        m = PKG_ZIP_PAT.search(f)
        if not m:
            continue
        parts = f.replace("\\", "/").split("/")
        for i, part in enumerate(parts):
            if PKG_ZIP_PAT.search(part) and not part.endswith(".zip"):
                pkg_root = "/".join(parts[: i + 1])
                pkg_dirs.setdefault(pkg_root, []).append("/".join(parts[i + 1:]))
                break
    return pkg_dirs


def parse(zip_path: str, workdir: Optional[str] = None) -> TRM:
    workdir = workdir or tempfile.mkdtemp(prefix="jb_parse_")
    res = unpack.unpack(zip_path, workdir)
    trm = TRM(source_zip=os.path.basename(zip_path))

    pkg_dirs = _package_dirs(res.files)
    if pkg_dirs:
        for pkg_root, files in sorted(pkg_dirs.items()):
            sub_no = sub_name = pkg_no = ""
            msub = SUB_DIR_PAT.search(pkg_root)
            if msub:
                sub_no, sub_name = "分标" + msub.group(1), msub.group(2)
            mpkg = PKG_ZIP_PAT.search(pkg_root)
            if mpkg:
                pkg_no = mpkg.group("package")
            errors = {f: res.warnings[f"{pkg_root}/{f}"] for f in files
                      if f"{pkg_root}/{f}" in res.warnings}
            parse_package_dir(os.path.join(workdir, pkg_root), files, trm,
                              sub_no=sub_no, sub_name=sub_name, pkg_no=pkg_no,
                              archive_errors=errors)
    else:
        # zip 本身就是一个包；分标/包号从 zip 路径推断
        sub_no = sub_name = pkg_no = ""
        msub = SUB_DIR_PAT.search(zip_path)
        if msub:
            sub_no, sub_name = "分标" + msub.group(1), msub.group(2).split("/")[0]
        mpkg = PKG_ZIP_PAT.search(os.path.basename(zip_path))
        if mpkg:
            pkg_no = mpkg.group("package")
        parse_package_dir(workdir, res.files, trm, sub_no=sub_no, sub_name=sub_name,
                          pkg_no=pkg_no, archive_errors=res.warnings)
    trm.submission_table = list({r.model_dump_json(): r for r in trm.submission_table}.values())
    trm.key_terms.submission_notes = list(dict.fromkeys(trm.key_terms.submission_notes))
    trm.warnings = list(dict.fromkeys(trm.warnings))
    return trm


@dataclass
class PackageFiles:
    """文档引擎需要回读的原始文件：六章主文件（母版）与各规范书 docx（逐条响应）。"""
    main_doc: Optional[str] = None
    spec_docs: dict[str, str] = field(default_factory=dict)   # pkg.spec_key → 可读取的 DOCX


def package_files(zip_path: str, pkg: Optional[PackageTRM] = None, sub_no: str = "", pkg_no: str = "",
                  workdir: Optional[str] = None) -> PackageFiles:
    """解压招标文件包，定位指定分标/包的主文件与规范书原件。workdir 生命周期由调用方管理。

    批次级 zip 含多个包时按 分标号 > 包号 匹配，匹配不到不采用其他包原件；候选不唯一时显式报错。
    """
    if pkg is not None:
        sub_no, pkg_no = sub_no or pkg.sub_no, pkg_no or pkg.pkg_no
    workdir = workdir or tempfile.mkdtemp(prefix="jb_master_")
    res = unpack.unpack(zip_path, workdir)
    out = PackageFiles()

    def matches(rel: str) -> bool:
        msub, mpkg = SUB_DIR_PAT.search(rel), PKG_ZIP_PAT.search(rel)
        identities = list(ECP_IDENTITY_PAT.finditer(rel))
        if identities and re.fullmatch(r"\d{6}-\d{7}-\d{4}", sub_no):
            if not any(m.group(1) == sub_no and (not pkg_no or m.group(3) == pkg_no) for m in identities):
                return False
        return (not msub or not sub_no or "分标" + msub.group(1) == sub_no) and (
            not mpkg or not pkg_no or mpkg.group("package") == pkg_no)

    paths = [f for f in res.files if matches(f)]
    dirs = _package_dirs(res.files)
    if dirs:
        # 不同分标常有同名「包1」和同名主文件。按 TRM 中相对于包目录的原件路径
        # 交叉定位，主文件与每份规范必须在同一个目录，不能分别从不同分标凑齐。
        evidence = set()
        if pkg is not None:
            for category in (classify.MAIN_DOC, classify.GOODS_LIST_XLSX, classify.SPEC_DOC):
                evidence.update(pkg.sources.get(category, []))
            evidence.update(sd.source for sd in pkg.spec_docs if sd.source)
        scopes = [root for root, files in dirs.items() if matches(root + "/")
                  and evidence.issubset(files)]
        if len(scopes) > 1:
            raise ValueError("本包主文件不唯一，需人工核对原件")
        if not scopes:
            if evidence:
                raise ValueError("本包原件缺失或与清单、规范书来源不一致，请核对原件")
            return out
        paths = [f for f in paths if f.startswith(scopes[0] + "/")]
    cands = [f for f in paths if classify.classify_file(f) == classify.MAIN_DOC]
    cands = tender.unique_sources(workdir, cands)
    if len(cands) > 1:
        raise ValueError("本包主文件不唯一，需人工核对原件")
    if cands:
        out.main_doc = os.path.join(workdir, cands[0])
    for sd in (pkg.spec_docs if pkg is not None else []):
        src = sd.source.replace("\\", "/")
        hits = [f for f in paths if (
            f.replace("\\", "/") == src or f.replace("\\", "/").endswith("/" + src))]
        hits = tender.unique_sources(workdir, hits)
        if len(hits) != 1:
            raise ValueError(f"本包规范书原件缺失或不唯一：{src}")
        out.spec_docs[pkg.spec_key(sd)] = str(readable_word(Path(workdir) / hits[0], workdir))
    return out


def main_doc_for_package(zip_path: str, sub_no: str = "", pkg_no: str = "",
                         workdir: Optional[str] = None) -> Optional[str]:
    """六章主文件绝对路径（母版用）；见 package_files。"""
    return package_files(zip_path, None, sub_no, pkg_no, workdir).main_doc
