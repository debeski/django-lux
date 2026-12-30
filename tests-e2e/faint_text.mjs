// Runs in the page: every visible text below WCAG AA (4.5:1, 3:1 for large text), judged against the
// most favourable colour behind it. `page.evaluate(faintText)`, or with a selector to stay inside it.
export function faintText(within) {
  const parse = (value) => {
    const out = [];
    for (const m of value.matchAll(/rgba?\(([^)]+)\)/g)) {
      const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
      out.push([...p.slice(0, 3), p.length > 3 ? p[3] : 1]);
    }
    for (const m of value.matchAll(/color\(srgb ([^)]+)\)/g)) {
      const p = m[1].split(/[ /]+/).filter(Boolean).map(Number);
      out.push([...p.slice(0, 3).map((v) => v * 255), p.length > 3 ? p[3] : 1]);
    }
    return out;
  };
  const over = (top, under) => top.slice(0, 3).map((v, i) => v * top[3] + under[i] * (1 - top[3]));
  const luminance = (colour) => {
    const l = colour.map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return l[0] * 0.2126 + l[1] * 0.7152 + l[2] * 0.0722;
  };
  const ratio = (a, b) => {
    const x = luminance(a);
    const y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  };
  const distinct = (colours) => [...new Map(colours.map((colour) => [colour.map(Math.round).join(), colour])).values()];
  const surfaces = (element) => {
    const chain = [];
    // The name of a filter lies over its field, not in it.
    const field = element.closest('.dlux-filter-name')?.parentElement.querySelector('input, select, textarea');
    for (let node = field || element; node; node = node.parentElement) chain.unshift(node);
    let current = [[255, 255, 255]];
    for (const node of chain) {
      const style = getComputedStyle(node);
      const fill = parse(style.backgroundColor)[0];
      if (fill && fill[3] > 0) current = current.map((under) => over(fill, under));
      if (style.backgroundImage.includes('gradient')) {
        const stops = parse(style.backgroundImage).filter((stop) => stop[3] > 0);
        if (stops.length) {
          // A solid gradient hides what is under it; through a see-through one that shows too.
          const painted = stops.flatMap((stop) => current.map((under) => over(stop, under)));
          current = distinct(stops.every((stop) => stop[3] === 1) ? painted : [...current, ...painted]);
        }
      }
    }
    return current;
  };
  const faint = {};
  const written = [];
  const walker = document.createTreeWalker(within ? document.querySelector(within) : document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) written.push([walker.currentNode.textContent.trim(), walker.currentNode.parentElement]);
  // What is typed on the sign-in pages is not a text node.
  for (const field of document.querySelectorAll('.page .left input')) written.push([field.value, field]);
  for (const [text, element] of written) {
    if (!text || !element?.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const box = element.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    if (element.closest('[disabled],.disabled,[aria-disabled=true],script,style')) continue;
    const style = getComputedStyle(element);
    const ink = parse(style.color)[0];
    if (!ink) continue;
    let opacity = 1;
    for (let node = element; node; node = node.parentElement) opacity *= Number(getComputedStyle(node).opacity);
    const size = parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
    const found = surfaces(element)
      .map((under) => [ratio(over([...ink.slice(0, 3), ink[3] * opacity], under), under), under])
      .sort((a, b) => b[0] - a[0])[0];
    if (found[0] < (large ? 3 : 4.5)) {
      const key = `${element.tagName.toLowerCase()}.${[...element.classList].slice(0, 4).join('.')}`;
      if (!faint[key] || faint[key].ratio > found[0]) {
        faint[key] = {
          ratio: Number(found[0].toFixed(2)),
          text: text.slice(0, 30),
          color: style.color,
          on: found[1].map(Math.round).join(','),
        };
      }
    }
  }
  return faint;
}
