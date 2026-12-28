// Home page behaviour. Figures and countries come from data.js (scripts/make_site_data.py).
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const press = (group, chosen) => {
    for (const b of group.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b === chosen));
  };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Copy buttons
  for (const button of document.querySelectorAll("[data-copy]")) {
    const label = button.querySelector(".do");
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy);
        label.textContent = "Copied";
      } catch {
        getSelection().selectAllChildren(button.querySelector("code"));
        label.textContent = "Selected";
      }
      setTimeout(() => (label.textContent = "Copy"), 2000);
    });
  }

  // First table: the lines as published, then marked, then read
  const stage = $("stage");
  const views = stage.querySelector(".switch");
  let timers = [];
  const show = (view) => {
    timers.forEach(clearTimeout);
    timers = [];
    stage.classList.toggle("is-raw", view === "raw");
    stage.classList.toggle("is-read", view === "read");
    press(views, views.querySelector(`[data-view=${view}]`));
    for (const kind of ["raw", "read"]) {
      for (const node of stage.querySelectorAll(`.swap .${kind}`)) node.ariaHidden = String(kind !== view);
    }
  };
  const later = (ms, run) => timers.push(setTimeout(run, ms));
  views.addEventListener("click", (event) => {
    const view = event.target.dataset.view;
    if (!view) return;
    stage.classList.add("is-marked");
    show(view);
  });
  show("read");
  if (!still) {
    show("raw");
    new IntersectionObserver((entries, observer) => {
      if (!entries[0].isIntersecting) return;
      observer.disconnect();
      later(900, () => stage.classList.add("is-marked"));
      later(2900, () => show("read"));
    }, { threshold: 0.35 }).observe(stage);
  }

  // Chores crossed out when they come into view
  const chores = $("chores");
  new IntersectionObserver((entries, observer) => {
    if (!entries[0].isIntersecting) return;
    chores.classList.add("done");
    observer.disconnect();
  }, { threshold: 0.4 }).observe(chores);

  // Time estimate
  const SECONDS_PER_REPORT = 303 / 12; // measured: 12 reports in 303 s, version 0.7, empty cache
  const duration = (minutes) => {
    const total = Math.max(1, Math.round(minutes));
    if (total < 60) return `${total} min`;
    const hours = Math.floor(total / 60);
    return total % 60 && hours < 10 ? `${hours} h ${total % 60} min` : `${Math.round(total / 60)} h`;
  };
  let counting = 0;
  const estimate = () => {
    cancelAnimationFrame(counting);
    const [companies, years, minutes] = ["companies", "years", "minutes"].map((name) => {
      const value = Number($(`c-${name}`).value);
      $(`o-${name}`).textContent = value;
      return value;
    });
    const hand = companies * years * minutes;
    const tool = (companies * years * SECONDS_PER_REPORT) / 60;
    const gain = hand - tool;
    const days = gain / 60 / 8;
    $("r-gain").textContent = duration(gain);
    $("r-days").textContent =
      days < 1 ? "" : `About ${days < 10 ? Number(days.toFixed(1)) : Math.round(days)} working days of 8 hours`;
    $("r-hand").textContent = duration(hand);
    $("r-tool").textContent = duration(tool);
    const longest = Math.max(hand, tool);
    $("b-hand").style.width = `${(100 * hand) / longest}%`;
    $("b-tool").style.width = `${(100 * tool) / longest}%`;
  };
  $("calc").addEventListener("input", estimate);
  $("calc").addEventListener("submit", (event) => event.preventDefault());
  estimate();
  if (!still) {
    // The time saved counts up once, when it comes into view
    new IntersectionObserver((entries, observer) => {
      if (!entries[0].isIntersecting) return;
      observer.disconnect();
      const [c, y, m] = ["companies", "years", "minutes"].map((name) => Number($(`c-${name}`).value));
      const gain = c * y * (m - SECONDS_PER_REPORT / 60);
      const began = performance.now();
      const step = (now) => {
        const t = Math.min(1, (now - began) / 1100);
        $("r-gain").textContent = duration(gain * (1 - (1 - t) ** 3));
        if (t < 1) counting = requestAnimationFrame(step);
      };
      counting = requestAnimationFrame(step);
    }, { threshold: 0.5 }).observe($("gain"));
  }

  // Tabs
  const tabs = [...document.querySelectorAll("[role=tab]")];
  const open = (tab, focus) => {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      $(t.getAttribute("aria-controls")).hidden = !on;
    }
    if (focus) tab.focus();
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => open(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (step) open(tabs[(i + step + tabs.length) % tabs.length], true);
    });
  });
  open(tabs[0]);

  if (!window.EUROFIN) return;
  const { companies, countries, rates } = window.EUROFIN;

  // Live statements
  const perShare = (cell) => cell.unit.includes("/");
  const currency = (cell) => cell.unit.replace(/iso4217:/g, "").split("/")[0];
  // Conversion for display: the period's average rate, or the closing rate for a balance sheet
  const target = (cell) => state.money || currency(cell);
  const perEuro = (cell, money) =>
    money === "EUR" ? 1 : rates[cell.period_start ? `${cell.period_start}/${cell.period_end}` : cell.period_end][money];
  const converted = (cell) =>
    target(cell) === currency(cell) ? cell.value : (cell.value / perEuro(cell, currency(cell))) * perEuro(cell, target(cell));
  const amount = (cell) => {
    const value = perShare(cell) ? converted(cell) : converted(cell) / 1e6;
    const [least, most] = perShare(cell) ? [2, 3] : [0, 0];
    const text = Math.abs(value).toLocaleString("en-GB", { minimumFractionDigits: least, maximumFractionDigits: most });
    return value < 0 && text !== "0" ? `−${text}` : text;
  };
  const day = (iso) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  const state = { company: "inditex", kind: "income", item: "revenue", year: null, money: "EUR" };

  const facts = (pairs) => pairs.map(([term, text]) => el("div", {}, el("dt", { textContent: term }), el("dd", { textContent: text })));

  const rateText = (cell) => {
    const rate = perEuro(cell, currency(cell)) / perEuro(cell, target(cell));
    const kind = cell.period_start ? "average over the period" : "at the closing date";
    return `${rate.toLocaleString("en-GB", { maximumFractionDigits: 4 })} ${currency(cell)} for 1 ${target(cell)}, ${kind}`;
  };

  const drawProof = () => {
    const { years, rows } = companies[state.company].statements[state.kind];
    const row = rows.find((r) => r.item === state.item);
    const cell = row.cells[years.indexOf(state.year)];
    $("p-item").textContent = `${row.label}, ${state.year}`;
    $("p-value").textContent = `${amount(cell)}${perShare(cell) ? "" : " M"} ${target(cell)}`;
    $("p-value").classList.toggle("neg", cell.value < 0);

    const values = row.cells.map((c) => (c ? converted(c) : 0));
    const top = Math.max(0, ...values);
    const span = top - Math.min(0, ...values) || 1;
    const bars = $("bars");
    if (bars.children.length !== years.length) {
      bars.replaceChildren(...years.map(() => el("div", {}, el("i"), el("b"), el("span"))));
    }
    years.forEach((year, i) => {
      const [bar, zero, label] = bars.children[i].children;
      const scale = 80 / span;
      bar.style.top = `${(top - Math.max(0, values[i])) * scale}%`;
      bar.style.height = `${Math.abs(values[i]) * scale}%`;
      zero.style.top = `${top * scale}%`;
      label.textContent = year;
      bars.children[i].className = `${values[i] < 0 ? "below" : ""} ${year === state.year ? "on" : ""}`;
    });

    const period = cell.period_start ? `${day(cell.period_start)} to ${day(cell.period_end)}` : day(cell.period_end);
    const raw = `${cell.xbrl_value.toLocaleString("en-GB", { maximumFractionDigits: 4 })} ${currency(cell)}`;
    $("p-facts").replaceChildren(
      ...facts([
        ["Tag in the report", cell.concept.split(":")[1]],
        ["Value in the report", cell.sign < 0 ? `${raw}, shown negative because it is money out` : raw],
        ...(target(cell) === currency(cell) ? [] : [["Exchange rate", rateText(cell)]]),
        ["Period", period],
        ["Report", `filings.xbrl.org no. ${cell.filing_id}`],
      ]),
    );
  };

  const drawTable = () => {
    const company = companies[state.company];
    const { years, rows } = company.statements[state.kind];
    const first = rows.flatMap((r) => r.cells).find(Boolean);
    const known = rows.find((r) => r.item === state.item && r.cells.some(Boolean)) || rows[0];
    state.item = known.item;
    if (!known.cells[years.indexOf(state.year)]) state.year = years[known.cells.findLastIndex(Boolean)];
    $("caption").textContent = `${company.name}, ${company.country}. Millions of ${target(first)}, except per share.`;
    $("rate").textContent =
      target(first) === currency(first)
        ? ""
        : `Converted on this page from ${currency(first)} with European Central Bank rates. eurofin itself returns the currency of the report.`;
    const table = $("table");
    table.tHead.replaceChildren(
      el("tr", {}, el("th", { scope: "col", textContent: "Fiscal year" }), ...years.map((y) => el("th", { scope: "col", className: "num", textContent: y }))),
    );
    table.tBodies[0].replaceChildren(
      ...rows.map((row) =>
        el(
          "tr",
          {},
          el("th", { scope: "row", textContent: row.label }),
          ...row.cells.map((cell, i) => {
            if (!cell) return el("td", {}, el("span", { ariaLabel: "Not reported", textContent: "" }));
            const button = el("button", { type: "button", textContent: amount(cell), className: cell.value < 0 ? "neg" : "" });
            const chosen = row.item === state.item && years[i] === state.year;
            button.setAttribute("aria-pressed", String(chosen));
            button.addEventListener("click", () => {
              Object.assign(state, { item: row.item, year: years[i] });
              press(table, button);
              drawProof();
              $("proof").scrollIntoView({ block: "nearest" }); // below the table on a phone
            });
            return el("td", {}, button);
          }),
        ),
      ),
    );
    drawProof();
  };

  for (const [key, company] of Object.entries(companies)) {
    const button = el("button", { type: "button", textContent: company.name });
    button.setAttribute("aria-pressed", String(key === state.company));
    button.addEventListener("click", () => {
      state.company = key;
      press($("companies"), button);
      drawTable();
    });
    $("companies").append(button);
  }
  $("kinds").addEventListener("click", (event) => {
    if (!event.target.dataset.kind) return;
    state.kind = event.target.dataset.kind;
    press($("kinds"), event.target);
    drawTable();
  });
  $("money").addEventListener("change", (event) => {
    state.money = event.target.value;
    drawTable();
  });
  drawTable();

  // Map of Europe
  const describe = (country) => {
    const parts = [el("h3", { textContent: country.name })];
    const say = (text) => parts.push(el("p", { textContent: text }));
    if (country.registry) {
      say(`Listed groups. Unlisted companies too, from this source: ${country.registry}.`);
      if (country.note) say(`${country.note[0].toUpperCase()}${country.note.slice(1)}.`);
      parts.push(el("code", { textContent: `eurofin show ${country.example}` }));
    } else if (country.listed) {
      say("Listed groups, by name, ticker or LEI.");
      say(`Unlisted companies are not covered: ${country.note}.`);
    } else {
      say("Not covered. The source of listed groups’ reports has none for this country.");
    }
    return parts;
  };
  const place = (country) => $("place").replaceChildren(...describe(country));
  // Room for the longest text, so that nothing moves under the pointer when the country changes
  const reserve = () => {
    const box = $("place");
    const probe = box.cloneNode(false);
    for (const name of ["id", "aria-live"]) probe.removeAttribute(name);
    probe.style.cssText = `position:absolute;visibility:hidden;min-height:0;width:${box.offsetWidth}px`;
    box.after(probe);
    const heights = countries.map((country) => {
      probe.replaceChildren(...describe(country));
      return probe.offsetHeight;
    });
    probe.remove();
    box.style.minHeight = `${Math.max(...heights)}px`;
  };
  const { EUROFIN_MAP } = window;
  if (!EUROFIN_MAP) return;
  const shape = (tag, attributes, ...children) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  };
  const DOTS = { MT: 6, LI: 5 }; // too small to see on this map
  const map = $("map");
  map.setAttribute("viewBox", `0 0 ${EUROFIN_MAP.size.join(" ")}`);
  map.append(shape("path", { class: "land", d: EUROFIN_MAP.land }));
  const picked = shape("path", { class: "outline" });
  const over = shape("path", { class: "outline over" });
  const name = shape("text", {});
  let chosen = null;
  const point = (country) => {
    const { path, label } = EUROFIN_MAP.countries[country.code];
    over.setAttribute("d", country === chosen ? "" : path);
    name.setAttribute("x", Math.min(Math.max(label[0], 130), EUROFIN_MAP.size[0] - 130));
    name.setAttribute("y", label[1] + (DOTS[country.code] ? -16 : 8));
    name.textContent = country.name;
    place(country);
  };
  const choose = (country) => {
    chosen = country;
    picked.setAttribute("d", EUROFIN_MAP.countries[country.code].path);
    for (const g of map.querySelectorAll("g")) g.setAttribute("aria-pressed", String(g.dataset.code === country.code));
    point(country);
  };
  for (const country of [...countries].sort((a, b) => a.name.localeCompare(b.name))) {
    const { path, label } = EUROFIN_MAP.countries[country.code];
    const g = shape(
      "g",
      { class: country.registry ? "all" : country.listed ? "listed" : "none", role: "button", tabindex: 0, "aria-label": country.name, "data-code": country.code },
      shape("path", { d: path }),
    );
    if (DOTS[country.code]) g.append(shape("circle", { class: "dot", cx: label[0], cy: label[1], r: DOTS[country.code] }));
    if (DOTS[country.code] || country.code === "LU") g.append(shape("circle", { class: "hit", cx: label[0], cy: label[1], r: 15 }));
    g.addEventListener("pointerenter", () => point(country));
    g.addEventListener("focus", () => point(country));
    g.addEventListener("pointerleave", () => point(chosen));
    g.addEventListener("blur", () => point(chosen));
    g.addEventListener("click", () => choose(country));
    g.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      choose(country);
    });
    map.append(g);
  }
  map.append(over, picked, name);
  choose(countries.find((country) => country.code === "FR"));
  document.fonts.ready.then(reserve);
  let width = 0;
  new ResizeObserver(([{ target }]) => {
    if (target.offsetWidth === width) return;
    width = target.offsetWidth;
    reserve();
  }).observe($("place"));
})();
