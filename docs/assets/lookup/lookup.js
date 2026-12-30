// "Look up a company": search, compare and share. Figures come from ee.json and lv.json
// (scripts/make_lookup_data.py), in thousands of euros, null when not reported.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const svg = (tag, attributes = {}, text) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const COLORS = ["#3450C8", "#D4570A", "#1A8F5A", "#B0408F"];
  const METRICS = { revenue: "Sales", net_income: "Net profit", total_assets: "Total assets", total_equity: "Equity" };
  const COUNTRIES = { EE: "Estonia", LV: "Latvia" };
  const EXAMPLE = ["LV:40203023760", "LV:40003053029", "LV:40003520643"]; // Lidl, Rimi, Maxima
  const SHOWN = 8;
  const LIMIT = COLORS.length;

  const companies = new Map();
  let years = [];
  let chosen = []; // [{ company, color }]: a company keeps its colour when another is removed
  let metric = "revenue";
  let matches = [];
  let active = -1;

  const fold = (text) =>
    text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

  // Millions of euros, with enough decimals for the largest figure of the table
  const digitsFor = (values) => {
    const top = Math.max(...values.filter((v) => v !== null).map(Math.abs), 0) / 1000;
    return top >= 1000 ? 0 : top >= 10 ? 1 : 2;
  };
  const millions = (value, digits) => {
    if (value === null) return "–";
    const text = Math.abs(value / 1000).toLocaleString("en", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    return (value < 0 && /[1-9]/.test(text) ? "−" : "") + text;
  };
  const change = (series) => {
    const first = series[0];
    const last = series[series.length - 1];
    if (first === null || last === null || first <= 0) return "–";
    const ratio = last / first;
    if (ratio >= 100) return "–"; // it started from almost nothing: the multiple says nothing
    if (ratio >= 11) return `×${Math.round(ratio).toLocaleString("en")}`;
    const text = Math.abs((ratio - 1) * 100).toFixed(1);
    return `${text === "0.0" ? "" : ratio < 1 ? "−" : "+"}${text}%`;
  };

  // Search ------------------------------------------------------------------------------------
  const input = $("q");
  const list = $("found");

  const search = (text) => {
    const code = text.trim().toUpperCase().replace(/\s+/g, "");
    if (/^((EE|LV):?)?\d{8,11}$/.test(code)) {
      const digits = code.replace(/\D/g, "");
      return ["EE", "LV"].map((c) => companies.get(`${c}:${digits}`)).filter(Boolean);
    }
    const words = fold(text).split(" ").filter(Boolean);
    if (!words.length) return [];
    const whole = [];
    const partial = [];
    for (const company of companies.values()) {
      if (words.every((w) => company.folded.includes(` ${w}`))) {
        (words.every((w) => company.folded.includes(` ${w} `)) ? whole : partial).push(company);
      }
    }
    return [...whole, ...partial];
  };

  const mark = (index) => {
    active = index;
    [...list.children].forEach((item, i) => item.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) {
      input.setAttribute("aria-activedescendant", `found-${index}`);
      list.children[index].scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  };
  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    mark(-1);
  };
  const suggest = () => {
    const all = search(input.value);
    matches = all.slice(0, SHOWN);
    list.replaceChildren(
      ...matches.map((company, i) => {
        const latest = company.series.revenue.findLast((v) => v !== null);
        const item = el("li", { id: `found-${i}`, role: "option" },
          el("span", { textContent: company.name }),
          el("span", { textContent: `${COUNTRIES[company.id.slice(0, 2)]}, €${millions(latest, latest >= 1e5 ? 0 : 1)}m` }));
        item.addEventListener("mousedown", (event) => event.preventDefault()); // keep the focus
        item.addEventListener("click", () => add(company));
        return item;
      }));
    list.hidden = !matches.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
    mark(matches.length ? 0 : -1);
    $("status").textContent = !input.value.trim() ? ""
      : !all.length ? "No company found here. It may be smaller, in another country, or registered under another name."
      : all.length > SHOWN ? `${all.length} companies found, the largest first. Add a word to narrow it down.`
      : "";
  };

  input.addEventListener("input", suggest);
  input.addEventListener("focus", () => input.value && suggest());
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close();
    else if (list.hidden) return;
    else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      mark((active + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length);
    } else if (event.key === "Enter" && active >= 0) {
      event.preventDefault();
      add(matches[active]);
    }
  });

  // Companies shown ---------------------------------------------------------------------------
  let example = false;
  const put = (company) => {
    if (!company || chosen.length >= LIMIT || chosen.some((c) => c.company === company)) return;
    chosen.push({ company, color: COLORS.find((color) => !chosen.some((c) => c.color === color)) });
  };
  const add = (company) => {
    if (example) chosen = [];
    example = false;
    const full = chosen.length >= LIMIT && !chosen.some((c) => c.company === company);
    put(company);
    input.value = "";
    close();
    $("status").textContent = full
      ? `${LIMIT} companies at most: remove one first.`
      : chosen.length < LIMIT ? "Search again to compare it with another company." : "";
    remember();
    draw();
  };
  const remove = (company) => {
    chosen = chosen.filter((c) => c.company !== company);
    example = false;
    $("status").textContent = "";
    remember();
    draw();
    input.focus();
  };

  // The address holds what is shown, so that it can be shared: #EE:10379733,EE:10054238&m=net_income
  const address = () =>
    `#${chosen.map((c) => c.company.id).join(",")}${metric === "revenue" ? "" : `&m=${metric}`}`;
  const remember = () =>
    history.replaceState(null, "", chosen.length ? address() : location.pathname + location.search);
  const restore = () => {
    const [ids, ...options] = decodeURIComponent(location.hash.slice(1)).split("&");
    const wanted = options.find((o) => o.startsWith("m="))?.slice(2);
    metric = Object.hasOwn(METRICS, wanted ?? "") ? wanted : "revenue";
    chosen = [];
    const asked = ids.toUpperCase().split(",").filter(Boolean);
    asked.forEach((id) => put(companies.get(id)));
    example = !asked.length;
    if (example) EXAMPLE.forEach((id) => put(companies.get(id)));
    const missing = asked.filter((id) => !companies.has(id));
    $("status").textContent = missing.length ? `Not on this page: ${missing.join(", ")}.`
      : example && chosen.length ? "Below, an example: Lidl, Rimi and Maxima in Latvia." : "";
    draw();
  };

  // Chart -------------------------------------------------------------------------------------
  const ticksFor = (low, high) => {
    const step = [1, 2, 2.5, 5, 10].map((n) => n * 10 ** Math.floor(Math.log10((high - low) / 4)))
      .find((s) => (high - low) / s <= 5);
    const ticks = [];
    for (let i = Math.floor(low / step); i <= Math.ceil(high / step); i++) ticks.push(i * step);
    return ticks;
  };

  const chart = () => {
    const box = $("chart");
    box.replaceChildren();
    const all = chosen.flatMap((c) => c.company.series[metric]).filter((v) => v !== null);
    if (!all.length) {
      box.append(el("p", { className: "small", textContent: "Not reported by the companies shown." }));
      return;
    }
    const narrow = box.clientWidth < 560;
    const [width, height, left, right, top, bottom] = narrow ? [640, 430, 80, 24, 14, 40] : [1100, 360, 70, 230, 14, 32];
    const ticks = ticksFor(Math.min(0, ...all), Math.max(0, ...all) || 1);
    const [low, high] = [ticks[0], ticks[ticks.length - 1]];
    const x = (i) => left + (i * (width - left - right)) / (years.length - 1);
    const y = (v) => top + ((high - v) * (height - top - bottom)) / (high - low);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${$("title").textContent}. The table below gives every figure.` });

    const step = Math.abs(ticks[1] - ticks[0]) / 1000;
    const digits = [0, 1, 2, 3].find((n) => Math.abs(step * 10 ** n - Math.round(step * 10 ** n)) < 1e-6) ?? 3;
    for (const tick of ticks) {
      root.append(svg("line", { class: tick === 0 ? "zero" : "grid", x1: left, x2: width - right, y1: y(tick), y2: y(tick) }));
      root.append(svg("text", { x: left - 10, y: y(tick) + 5, "text-anchor": "end" }, millions(tick, digits)));
    }
    years.forEach((year, i) => {
      if (!narrow || i % 2 === (years.length - 1) % 2) {
        root.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, year));
      }
    });

    const ends = [];
    for (const { company, color } of chosen) {
      const series = company.series[metric];
      let path = "";
      series.forEach((value, i) => {
        if (value === null) return;
        path += `${i && series[i - 1] !== null ? "L" : "M"}${x(i).toFixed(1)} ${y(value).toFixed(1)}`;
      });
      root.append(svg("path", { class: "line", d: path, stroke: color }));
      series.forEach((value, i) => {
        if (value !== null) root.append(svg("circle", { cx: x(i), cy: y(value), r: 5, fill: color }));
      });
      const last = series.findLastIndex((v) => v !== null);
      if (last >= 0) ends.push({ name: company.name, at: y(series[last]) });
    }
    if (!narrow && chosen.length > 1) {
      ends.sort((a, b) => a.at - b.at);
      ends.forEach((end, i) => { if (i) end.at = Math.max(end.at, ends[i - 1].at + 19); });
      const over = ends.length ? ends[ends.length - 1].at - (height - bottom) : 0;
      if (over > 0) ends.forEach((end) => { end.at -= over; });
      for (let i = ends.length - 2; i >= 0; i--) ends[i].at = Math.min(ends[i].at, ends[i + 1].at - 19);
      for (const { name, at } of ends) {
        const short = name.length > 27 ? `${name.slice(0, 26).trimEnd()}…` : name;
        root.append(svg("text", { class: "name", x: width - right + 14, y: at + 5 }, short));
      }
    }

    // One vertical line and one box follow the pointer to the nearest year
    const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" });
    root.prepend(cross);
    const tip = el("div", { className: "tip", hidden: true });
    const precision = digitsFor(all);
    root.addEventListener("pointermove", (event) => {
      const frame = root.getBoundingClientRect();
      const at = ((event.clientX - frame.left) / frame.width) * width;
      const i = Math.min(years.length - 1, Math.max(0, Math.round(((at - left) / (width - left - right)) * (years.length - 1))));
      cross.setAttribute("x1", x(i));
      cross.setAttribute("x2", x(i));
      cross.setAttribute("visibility", "visible");
      tip.replaceChildren(el("b", { textContent: years[i] }), ...chosen.map(({ company }) =>
        el("span", {}, el("span", { textContent: company.name }), el("span", { textContent: millions(company.series[metric][i], precision) }))));
      tip.hidden = false;
      const place = (x(i) / width) * frame.width;
      tip.style.left = `${Math.max(0, place + (place > frame.width / 2 ? -tip.offsetWidth - 14 : 14))}px`;
    });
    root.addEventListener("pointerleave", () => {
      tip.hidden = true;
      cross.setAttribute("visibility", "hidden");
    });
    box.append(root, tip);
  };

  // Table -------------------------------------------------------------------------------------
  const rows = () => chosen.length === 1
    ? Object.entries(METRICS).map(([key, label]) => [label, chosen[0].company.series[key]])
    : chosen.map(({ company }) => [company.name, company.series[metric]]);

  const table = () => {
    const lines = rows();
    const digits = digitsFor(lines.flatMap(([, series]) => series));
    const span = `${years[0]}–${years[years.length - 1]}`;
    $("table").tHead.replaceChildren(el("tr", {},
      el("th", { scope: "col", textContent: chosen.length === 1 ? "Figure" : "Company" }),
      ...[...years, span].map((title) => el("th", { scope: "col", textContent: title }))));
    $("table").tBodies[0].replaceChildren(...lines.map(([label, series]) => el("tr", {},
      el("th", { scope: "row", textContent: label }),
      ...series.map((v) => el("td", { textContent: millions(v, digits), className: v < 0 ? "neg" : "" })),
      el("td", { textContent: change(series) }))));
    $("caption").textContent = `€ million, by fiscal year. Last column: change from ${years[0]} to ${years[years.length - 1]}.`;
  };

  const draw = () => {
    $("answer").hidden = !chosen.length;
    if (!chosen.length) return;
    $("chosen").replaceChildren(...chosen.map(({ company, color }) => {
      const dot = el("i");
      dot.style.background = color;
      const button = el("button", { type: "button", textContent: "Remove", ariaLabel: `Remove ${company.name}` });
      button.addEventListener("click", () => remove(company));
      return el("li", {}, dot, company.name, button);
    }));
    for (const button of $("metrics").children) button.setAttribute("aria-pressed", String(button.dataset.metric === metric));
    $("title").textContent = `${METRICS[metric]}, € million`;
    chart();
    table();
    $("sources").replaceChildren(...chosen.flatMap(({ company }, i) => {
      const [country, code] = company.id.split(":");
      const href = country === "EE" ? `https://ariregister.rik.ee/eng/company/${code}` : `https://info.ur.gov.lv/#/legal-entity/${code}`;
      return [i ? ", " : "Official register: ", el("a", { href, textContent: company.name, rel: "noopener" })];
    }));
    const ids = chosen.map((c) => c.company.id);
    $("command").textContent = "pip install eurofin\n" + (ids.length === 1 ? `eurofin show ${ids[0]} -s all` : `eurofin compare ${ids.join(" ")} -m ${metric}`);
  };

  // Buttons -----------------------------------------------------------------------------------
  const copy = async (button, text) => {
    const label = button.textContent;
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Your browser blocked the copy";
    }
    button.disabled = true;
    setTimeout(() => { button.textContent = label; button.disabled = false; }, 1800);
  };
  $("share").addEventListener("click", (event) => copy(event.currentTarget, location.href.split("#")[0] + address()));
  $("copy").addEventListener("click", (event) => {
    const head = [`${chosen.length === 1 ? chosen[0].company.name : METRICS[metric]} (EUR thousand)`, ...years];
    copy(event.currentTarget, [head, ...rows().map(([label, series]) => [label, ...series.map((v) => v ?? "")])]
      .map((line) => line.join("\t")).join("\n"));
  });
  $("metrics").append(...Object.entries(METRICS).map(([key, label]) => {
    const button = el("button", { type: "button", textContent: label });
    button.dataset.metric = key;
    button.addEventListener("click", () => {
      metric = key;
      if (!example) remember();
      draw();
    });
    return button;
  }));

  // Start -------------------------------------------------------------------------------------
  const files = $("main").dataset.files.replace(/\/?$/, "/");
  Promise.allSettled(["ee", "lv"].map(async (name) => {
    const answer = await fetch(`${files}${name}.json`);
    if (!answer.ok) throw new Error(`${name}.json: ${answer.status}`);
    return answer.json();
  })).then((results) => {
    const read = results.filter((r) => r.status === "fulfilled").map((r) => r.value);
    if (!read.length) {
      $("status").textContent = "The figures could not be loaded. Reload the page to try again.";
      return;
    }
    years = [...new Set(read.flatMap((file) => file.years))].sort();
    const sorted = read.flatMap((file) => file.companies.map(([id, name, , ...figures]) => ({
      id, name, folded: ` ${fold(name)} `,
      series: Object.fromEntries(file.metrics.map((key, m) => [key, years.map((year) => figures[m][file.years.indexOf(year)] ?? null)])),
    })));
    const latest = (company) => company.series.revenue.findLast((v) => v !== null) ?? 0;
    sorted.sort((a, b) => latest(b) - latest(a)).forEach((company) => companies.set(company.id, company));
    $("scope").textContent = `Accounts since ${years[0]} of ${companies.size.toLocaleString("en")} companies with sales of €2 million or more, from the official registers. Nothing to install.`;
    $("updated").textContent = `Read on ${read.map((file) => file.updated).sort()[0]}.`;
    input.disabled = false;
    restore();
    if (read.length < results.length) $("status").textContent = "One of the two countries could not be loaded. Reload the page to try again.";
    addEventListener("hashchange", restore);
    let width = innerWidth;
    addEventListener("resize", () => { if (innerWidth !== width && chosen.length) { width = innerWidth; chart(); } });
  });
})();
