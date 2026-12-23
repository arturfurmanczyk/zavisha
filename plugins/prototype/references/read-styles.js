// Reads the look of the open page and returns it as text (JSON) in the shape `proto.py brand -` takes, plus `notes`.
// Read-only: it changes nothing on the page, sends nothing and reads no texts, form values or cookies.
(() => {
  const pixel = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (value) => {  // any CSS colour, also oklch() and color(), as [r, g, b, a]
    pixel.clearRect(0, 0, 1, 1);
    pixel.fillStyle = "rgba(0,0,0,0)";
    pixel.fillStyle = value;
    pixel.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pixel.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const over = (top, under) => [0, 1, 2].map((i) => Math.round(top[i] * top[3] + under[i] * (1 - top[3])));
  const hex = (c) => "#" + c.slice(0, 3).map((v) => v.toString(16).padStart(2, "0")).join("");
  const background = (el) => {  // the colour an element really stands on
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] === 1) break;
    }
    return layers.reduceRight((under, top) => over(top, under), [255, 255, 255]);
  };
  const visible = (el) => {
    const box = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return box.width > 4 && box.height > 4 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  };
  const all = (selector) => [...document.querySelectorAll(selector)].filter(visible).slice(0, 400);
  const colour = (el) => over(rgba(getComputedStyle(el).color), background(el));
  const saturated = (c) => Math.max(...c) - Math.min(...c) > 40;
  const most = (items, key) => {  // the item whose key is most common
    const count = new Map();
    for (const item of items) count.set(key(item), (count.get(key(item)) || 0) + 1);
    return items.length ? items.reduce((a, b) => (count.get(key(b)) > count.get(key(a)) ? b : a)) : null;
  };

  const tokens = {};
  const set = (name, value, from) => { if (value) tokens[name] = { value: String(value), from }; };
  const px = (v) => (/^[\d.]+px$/.test(v) ? v : null);

  const page = background(document.body);
  set("color-bg", hex(page), "page background");
  const paragraph = most(all("main p, article p, p, li"), (e) => hex(colour(e)) + getComputedStyle(e).fontSize)
    || document.body;
  const text = getComputedStyle(paragraph);
  set("color-text", hex(colour(paragraph)), "most common paragraph text");
  set("font-family", text.fontFamily, "most common paragraph text");
  set("font-size-base", px(text.fontSize), "most common paragraph text");
  const ratio = parseFloat(text.lineHeight) / parseFloat(text.fontSize);
  if (ratio >= 1 && ratio <= 2.5) set("line-height", ratio.toFixed(2), "most common paragraph text");
  const heading = all("h1")[0];
  if (heading) set("font-size-h1", px(getComputedStyle(heading).fontSize), "main heading");

  const buttons = all("button, [role=button], input[type=submit], a[class*=btn], a[class*=button]")
    .filter((e) => saturated(background(e)) && hex(background(e)) !== hex(page));
  const main = most(buttons, (e) => hex(background(e)));
  if (main) {
    const s = getComputedStyle(main);
    set("color-primary", hex(background(main)), "background of the most common coloured button");
    set("color-primary-text", hex(colour(main)), "text of the most common coloured button");
    if (px(s.borderTopLeftRadius)) set("radius", s.borderTopLeftRadius, "corner of the most common coloured button");
  } else {
    const link = most(all("a").filter((e) => saturated(colour(e))), (e) => hex(colour(e)));
    if (link) set("color-primary", hex(colour(link)), "most common coloured link (no coloured button found)");
  }

  const boxes = all("header, footer, section, aside, div, li, article, input");
  const surface = most(boxes.filter((e) => !saturated(background(e)) && hex(background(e)) !== hex(page)
    && Math.min(...background(e)) > 200 === Math.min(...page) > 200), (e) => hex(background(e)));
  if (surface) set("color-surface", hex(background(surface)), "most common section background");
  const edged = most(boxes.filter((e) => parseFloat(getComputedStyle(e).borderBottomWidth) > 0
    && rgba(getComputedStyle(e).borderBottomColor)[3] > 0), (e) => getComputedStyle(e).borderBottomColor);
  if (edged) {
    set("color-border", hex(over(rgba(getComputedStyle(edged).borderBottomColor), background(edged))),
      "most common box border");
  }
  const raised = most(boxes.filter((e) => getComputedStyle(e).boxShadow !== "none"),
    (e) => getComputedStyle(e).boxShadow);
  set("shadow", raised ? getComputedStyle(raised).boxShadow : "none",
    raised ? "most common box shadow" : "no box shadow on the page");

  const moving = all("a, button, div, img").filter((e) => parseFloat(getComputedStyle(e).transitionDuration) > 0);
  const step = most(moving, (e) => getComputedStyle(e).transitionDuration);
  const logo = all("header img, header svg, [class*=logo] img, [class*=logo] svg, img[class*=logo], svg[class*=logo]")[0];
  return JSON.stringify({
    source: location.origin + location.pathname,
    method: "browser",
    tokens,
    notes: {
      logo: logo ? `${logo.tagName.toLowerCase()}, ${Math.round(logo.getBoundingClientRect().width)} px wide` : null,
      transition: step ? getComputedStyle(step).transitionDuration : null,
      fonts: [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))].slice(0, 8),
      cookieWindowMayCover: Boolean(document.querySelector("[id*=cookie i], [class*=cookie i], [id*=consent i]")),
    },
  }, null, 1);
})();
