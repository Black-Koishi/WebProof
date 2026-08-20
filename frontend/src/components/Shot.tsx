import { useState } from 'react'
import { screenshotUrl } from '../api'

/** 截图缩略图：小尺寸展示，点击弹出全屏放大（lightbox） */
export default function Shot({ src, alt, size = 140 }: { src: string; alt?: string; size?: number }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <img
        src={screenshotUrl(src)}
        alt={alt ?? src}
        className="thumb"
        style={{ width: size }}
        title="点击放大"
        onClick={() => setOpen(true)}
      />
      {open && (
        <div className="lightbox" onClick={() => setOpen(false)}>
          <img src={screenshotUrl(src)} alt={alt ?? src} />
          <span className="lightbox-close">✕</span>
        </div>
      )}
    </>
  )
}
