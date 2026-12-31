// The lists of the Tables and data step draw their own arrow. Of each shown one: does its text end before the
// arrow, and is there room for the whole of what is chosen?

export const listArrows = (page, within) => page.evaluate((selector) => {
  const pen = document.createElement('canvas').getContext('2d');
  return [...document.querySelectorAll(`${selector} .dlux-table-sorting__choice select`)].filter((list) => list.checkVisibility()).map((list) => {
    const style = getComputedStyle(list);
    const rtl = style.direction === 'rtl';
    const box = list.getBoundingClientRect();
    const arrow = list.parentElement.querySelector('.bi').getBoundingClientRect();
    const zoom = box.width / list.offsetWidth;
    const reserved = parseFloat(rtl ? style.paddingLeft : style.paddingRight);
    pen.font = style.font;
    return {
      text: list.selectedOptions[0].text.trim(),
      clear: reserved - (rtl ? arrow.right - box.left : box.right - arrow.left) / zoom >= 3,
      whole: pen.measureText(list.selectedOptions[0].text.trim()).width <= list.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) + 0.5,
    };
  });
}, within);
