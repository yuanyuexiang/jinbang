import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Modal, Pagination, Space, Spin } from 'antd'
import { DownloadOutlined, EyeOutlined, ZoomInOutlined, ZoomOutOutlined } from '@ant-design/icons'
import { api, ApiError, type AttachmentPreview } from '../api'
import { errorMessage } from '../uiLabels'
import { DocumentReader } from './DocumentReader'
import './AttachmentLink.css'

type AttachmentRef = { id: string; filename: string; page?: number | null }

function PreviewFile({ file, page, filename, zoom }: {
  file: Exclude<AttachmentPreview, { kind: 'document' }>; page: number; filename: string; zoom: number
}) {
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const src = URL.createObjectURL(file.blob)
    setUrl(src)
    return () => URL.revokeObjectURL(src)
  }, [file.blob])
  if (!url) return null
  if (file.kind === 'pdf') return <object data={`${url}#page=${page}`} type="application/pdf" aria-label={filename}>
    浏览器无法预览此 PDF，请下载原件查看。
  </object>
  if (failed) return <Alert type="warning" showIcon message="此页显示失败，请下载原件查看。" />
  return <div className="attachment-preview-sheet">
    <img src={url} alt={`${filename} 第 ${page} 页`} style={{ width: `${zoom}%` }} onError={() => setFailed(true)} />
  </div>
}

function PreviewDialog({ id, filename, page: initialPage, onClose }: AttachmentRef & { onClose: () => void }) {
  const [page, setPage] = useState(initialPage || 1)
  const [zoom, setZoom] = useState(100)
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ['attachment-preview', id, page],
    queryFn: ({ signal }) => api.previewAttachment(id, page, signal),
    retry: false, gcTime: 0,
  })
  const status = error instanceof ApiError ? error.status : undefined
  const unavailable = status === 404 || status === 403
  const retryable = !status || status >= 500
  return <Modal open centered className="jb-dialog attachment-preview" width="min(1080px, 96vw)"
    title={<div className="attachment-preview-title" title={filename}>附件预览 · {filename}</div>}
    onCancel={onClose} footer={<div className="attachment-preview-actions">
      {data?.kind === 'image' && <Space className="attachment-zoom" size={4}>
        <Button type="text" aria-label="缩小" icon={<ZoomOutOutlined />} disabled={zoom <= 25} onClick={() => setZoom(zoom - 25)} />
        <Button type="text" title="适合宽度" onClick={() => setZoom(100)}>{zoom}%</Button>
        <Button type="text" aria-label="放大" icon={<ZoomInOutlined />} disabled={zoom >= 300} onClick={() => setZoom(zoom + 25)} />
      </Space>}
      {data?.kind === 'image' && data.pages > 1 && <Pagination simple current={page} total={data.pages} pageSize={1}
        showSizeChanger={false} onChange={setPage} />}
      <Space className="attachment-preview-buttons">
        {!unavailable && <Button icon={<DownloadOutlined />} href={api.attachmentUrl(id)} download>下载原件</Button>}
        <Button onClick={onClose}>关闭</Button>
      </Space>
    </div>}>
    {isLoading && <div className="attachment-preview-loading"><Spin />正在加载附件…</div>}
    {error && <Alert type="warning" showIcon message={errorMessage(error)}
      action={page > 1 && status === 422 ? <Button onClick={() => setPage(1)}>查看第一页</Button>
        : retryable && <Button onClick={() => void refetch()}>重试</Button>} />}
    {data?.kind === 'document' && <DocumentReader document={data.document} />}
    {data && data.kind !== 'document' && <PreviewFile key={page} file={data} page={page} filename={filename} zoom={zoom} />}
  </Modal>
}

/** 只有打开的附件才发起鉴权请求；关掉预览不改变所在表单和抽屉。 */
export default function AttachmentLink({ id, filename, page, label }: AttachmentRef & { label?: string }) {
  const [open, setOpen] = useState(false)
  return <>
    <button type="button" className="attachment-link" aria-haspopup="dialog" title={`预览 ${filename}`} onClick={() => setOpen(true)}>
      <EyeOutlined aria-hidden />{label || filename}
    </button>
    {open && <PreviewDialog key={id} id={id} filename={filename} page={page} onClose={() => setOpen(false)} />}
  </>
}
