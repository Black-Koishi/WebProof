import { RefObject, useEffect, useState } from 'react'

export function useAdaptivePageSize(panelRef: RefObject<HTMLElement>, options: {
  initialReservedHeight: number
  rowHeight?: number
  tableHeaderHeight?: number
  paginationHeight?: number
  minimum?: number
  maximum?: number
  mobileSize?: number
  totalItems?: number
}) {
  const {
    initialReservedHeight,
    rowHeight = 47,
    tableHeaderHeight = 36,
    paginationHeight = 53,
    minimum = 6,
    maximum = 50,
    mobileSize = 10,
    totalItems,
  } = options
  const [pageSize, setPageSize] = useState(() => {
    if (typeof window === 'undefined') return mobileSize
    return Math.max(minimum, Math.min(maximum, Math.floor((window.innerHeight - initialReservedHeight) / rowHeight)))
  })

  useEffect(() => {
    const panel = panelRef.current
    if (!panel) return
    const update = () => {
      if (window.innerWidth <= 760) {
        setPageSize(mobileSize)
        return
      }
      const toolbarHeight = panel.querySelector<HTMLElement>('.list-toolbar')?.offsetHeight ?? 46
      const availableWithoutPager = panel.clientHeight - toolbarHeight - tableHeaderHeight
      const capacityWithoutPager = Math.max(minimum, Math.min(maximum, Math.floor(availableWithoutPager / rowHeight)))
      const needsPager = totalItems == null || totalItems > capacityWithoutPager
      const pagerHeight = needsPager
        ? panel.querySelector<HTMLElement>('.table-pagination')?.offsetHeight ?? paginationHeight
        : 0
      const next = needsPager
        ? Math.max(minimum, Math.min(maximum, Math.floor((availableWithoutPager - pagerHeight) / rowHeight)))
        : capacityWithoutPager
      setPageSize((current) => current === next ? current : next)
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(panel)
    return () => observer.disconnect()
  }, [maximum, minimum, mobileSize, paginationHeight, panelRef, rowHeight, tableHeaderHeight, totalItems])

  return pageSize
}
