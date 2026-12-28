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
  const estimate = () => {
    const [companies, years, minutes] = ["companies", "years", "minutes"].map((name) => {
      const value = Number($(`c-${name}`).value);
      $(`o-${name}`).textContent = value;
      return value;
    });
    const hand = companies * years * minutes;
    const tool = (companies * years * SECONDS_PER_REPORT) / 60;
    $("r-hand").textContent = duration(hand);
    $("r-tool").textContent = duration(tool);
    const longest = Math.max(hand, tool);
    $("b-hand").style.width = `${(100 * hand) / longest}%`;
    $("b-tool").style.width = `${(100 * tool) / longest}%`;
  };
  $("calc").addEventListener("input", estimate);
  $("calc").addEventListener("submit", (event) => event.preventDefault());
  estimate();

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
  const { companies, countries } = window.EUROFIN;

  // Live statements
  const perShare = (cell) => cell.unit.includes("/");
  const amount = (cell) => {
    const value = perShare(cell) ? cell.value : cell.value / 1e6;
    const [least, most] = perShare(cell) ? [2, 3] : [0, 0];
    const text = Math.abs(value).toLocaleString("en-GB", { minimumFractionDigits: least, maximumFractionDigits: most });
    return value < 0 && text !== "0" ? `−${text}` : text;
  };
  const currency = (cell) => cell.unit.replace(/iso4217:/g, "").split("/")[0];
  const day = (iso) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  const state = { company: "inditex", kind: "income", item: "revenue", year: null };

  const facts = (pairs) => pairs.map(([term, text]) => el("div", {}, el("dt", { textContent: term }), el("dd", { textContent: text })));

  const drawProof = () => {
    const { years, rows } = companies[state.company].statements[state.kind];
    const row = rows.find((r) => r.item === state.item);
    const cell = row.cells[years.indexOf(state.year)];
    $("p-item").textContent = `${row.label}, ${state.year}`;
    $("p-value").textContent = `${amount(cell)}${perShare(cell) ? "" : " m"} ${currency(cell)}`;
    $("p-value").classList.toggle("neg", cell.value < 0);

    const values = row.cells.map((c) => (c ? c.value : 0));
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
        ["Tag in the report", cell.concept],
        ["Value in the report", cell.sign < 0 ? `${raw}, shown negative because it is money out` : raw],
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
    $("caption").textContent = `${company.name}, ${company.country}. Millions of ${currency(first)}, except per share.`;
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
  drawTable();

  // Country tiles: [column, row] on an 8-column grid, roughly where each country is
  const TILES = {
    IS: [1, 1], NO: [4, 1], SE: [5, 1], FI: [6, 1], DK: [4, 2], EE: [6, 2],
    IE: [1, 3], GB: [2, 3], NL: [3, 3], DE: [4, 3], PL: [5, 3], LV: [6, 3],
    BE: [2, 4], LU: [3, 4], CZ: [4, 4], SK: [5, 4], LT: [6, 4],
    FR: [2, 5], LI: [3, 5], AT: [4, 5], HU: [5, 5], RO: [6, 5],
    PT: [1, 6], ES: [2, 6], IT: [3, 6], SI: [4, 6], HR: [5, 6], BG: [6, 6],
    MT: [3, 7], GR: [6, 7], CY: [8, 7],
  };
  const place = (country) => {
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
    $("place").replaceChildren(...parts);
  };
  for (const country of countries) {
    const [column, row] = TILES[country.code] || [];
    if (!column) continue;
    const button = el("button", {
      type: "button",
      textContent: country.code,
      title: country.name,
      ariaLabel: country.name,
      className: country.registry ? "all" : country.listed ? "listed" : "none",
    });
    button.style.gridArea = `${row} / ${column}`;
    button.setAttribute("aria-pressed", String(country.code === "DK"));
    button.addEventListener("click", () => {
      press($("map"), button);
      place(country);
    });
    $("map").append(button);
    if (country.code === "DK") place(country);
  }
})();
