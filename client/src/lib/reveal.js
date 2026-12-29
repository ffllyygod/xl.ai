// Scroll an element into view inside its own box. scrollIntoView would also move the page around the box.
export function reveal(element, box, atTop) {
  if (!element || !box) return
  const [inner, outer] = [element.getBoundingClientRect(), box.getBoundingClientRect()]
  // Row numbers, column names and letters stay in place and cover the edges of a grid.
  const [left, top] = box.classList.contains('grid') ? [60, 66] : [0, 0]
  if (atTop) box.scrollTop += inner.top - outer.top - 24
  else if (inner.top < outer.top + top) box.scrollTop += inner.top - outer.top - top
  else if (inner.bottom > outer.bottom) box.scrollTop += inner.bottom - outer.bottom + 12
  if (inner.left < outer.left + left) box.scrollLeft += inner.left - outer.left - left
  else if (inner.right > outer.right) box.scrollLeft += inner.right - outer.right + 12
}
