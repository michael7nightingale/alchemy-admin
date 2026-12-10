const sidebarClosed = () => localStorage.getItem("aa-sidebar") === "closed";
document.body.classList.toggle("aa-closed", sidebarClosed());

document.addEventListener("click", (e) => {
  const target = (selector) => e.target.closest(selector);
  if (target("[data-theme]")) {
    localStorage.setItem("aa-theme", target("[data-theme]").dataset.theme);
    applyTheme();
  } else if (target("[data-sidebar-toggle]")) {
    if (matchMedia("(min-width: 1280px)").matches) {
      localStorage.setItem("aa-sidebar", document.body.classList.toggle("aa-closed") ? "closed" : "open");
    } else {
      document.body.classList.toggle("aa-open");
    }
  } else if (target("[data-open]")) {
    const sheet = document.getElementById(target("[data-open]").dataset.open);
    sheet.hidden = !sheet.hidden;
  } else if (target("[data-palette]")) {
    openPalette();
  } else if (target("[data-details]")) {
    const row = document.getElementById(target("[data-details]").dataset.details);
    row.hidden = !row.hidden;
  } else if (target("[data-nav-title]")) {
    target("[data-nav-group]").classList.toggle("aa-collapsed");
  }
  const popover = target("[data-popover]");
  const menu = document.getElementById("user-menu");
  if (popover) menu.hidden = !menu.hidden;
  else if (menu && !target("#user-menu")) menu.hidden = true;
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelectorAll(".aa-sheet").forEach((sheet) => (sheet.hidden = true));
  const search = document.getElementById("searchbar");
  if (e.key === "/" && search && !e.target.closest("input, textarea, select")) { e.preventDefault(); search.focus(); }
});

document.addEventListener("change", (e) => {
  if (e.target.matches("[data-check-all]")) {
    document.querySelectorAll("input[name=id]").forEach((box) => (box.checked = e.target.checked));
  } else if (e.target.matches(".aa-file")) {
    e.target.parentElement.querySelector("[data-file-name]").textContent = e.target.files[0]?.name ?? "";
  }
});

document.addEventListener("submit", (e) => {
  const button = e.submitter;
  // The action dropdown only applies to its own "Apply" button, not to row or toolbar buttons.
  const option = !button?.name && !button?.formAction.includes("bulk-update")
    ? e.target.querySelector("select[name=action] option:checked") : null;
  const message = button?.dataset.confirm || e.target.dataset.confirm || option?.dataset.confirm;
  if (message && !confirm(message)) e.preventDefault();
});

// Relation picker: server-side search, single or multiple.
function initPicker(picker) {
  const { name, url } = picker.dataset;
  const multiple = "multiple" in picker.dataset;
  const selected = picker.querySelector(".selected");
  const input = picker.querySelector("input[type=search]");
  const menu = picker.querySelector(".menu-list");
  let timer, request = 0;

  const add = ({ id, label }) => {
    if (!multiple) selected.replaceChildren();
    else if ([...selected.children].some((c) => c.dataset.id === id)) return;
    const chip = Object.assign(document.createElement("span"), { className: "aa-chip bg-base-100 font-medium rounded-default text-important dark:bg-base-800", textContent: label });
    chip.dataset.id = id;
    chip.append(
      Object.assign(document.createElement("input"), { type: "hidden", name, value: id }),
      Object.assign(document.createElement("button"), { type: "button", textContent: "✕", ariaLabel: "Remove" }),
    );
    selected.append(chip);
  };

  const search = async () => {
    const current = ++request;
    const response = await fetch(`${url}?q=${encodeURIComponent(input.value)}`);
    if (!response.ok || current !== request) return;
    const options = await response.json();
    menu.replaceChildren(...options.map((option) => {
      const button = Object.assign(document.createElement("button"), { type: "button", textContent: option.label });
      button.addEventListener("click", () => { add(option); input.value = ""; menu.hidden = true; });
      return button;
    }));
    if (!options.length) menu.textContent = picker.dataset.empty;
    menu.hidden = false;
  };

  input.addEventListener("focus", search);
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 200); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); menu.querySelector("button")?.click(); }
    if (e.key === "Escape") menu.hidden = true;
  });
  picker.addEventListener("focusout", (e) => { if (!picker.contains(e.relatedTarget)) menu.hidden = true; });
  // Keep focus on the input while clicking an option (Safari does not focus buttons).
  menu.addEventListener("mousedown", (e) => e.preventDefault());
  selected.addEventListener("click", (e) => { if (e.target.matches("button")) e.target.closest("[data-id]").remove(); });
}
document.querySelectorAll(".picker:not([data-readonly])").forEach(initPicker);

// Inline rows.
document.addEventListener("click", (e) => {
  const button = e.target.closest("[data-add-row]");
  if (!button) return;
  const section = button.closest(".inline");
  // ":scope >" keeps a nested block from picking up the template of the block inside it.
  const body = section.querySelector(":scope > .inline-body");
  // A <template> parses both table rows and block markup as written.
  const holder = document.createElement("template");
  holder.innerHTML = body.querySelector(":scope > template").innerHTML.replaceAll(section.dataset.placeholder, section.dataset.next++);
  const row = holder.content.firstElementChild;
  body.querySelector(":scope > .inline-rows, :scope > table > .inline-rows").append(row);
  row.querySelectorAll(".picker:not([data-readonly])").forEach(initPicker);
  row.querySelectorAll(".aa-tags").forEach(initTags);
});

// Tabs.
const tabs = [...document.querySelectorAll("[data-tab]")];
const panels = [...document.querySelectorAll("[data-panel]")];
const showTab = (id) => {
  tabs.forEach((tab) => tab.setAttribute("aria-selected", tab.dataset.tab === id));
  panels.forEach((panel) => (panel.hidden = panel.dataset.panel !== id));
};
tabs.forEach((tab) => tab.addEventListener("click", () => showTab(tab.dataset.tab)));
if (tabs.length) showTab(panels.find((p) => p.querySelector(".invalid"))?.dataset.panel ?? "0");
// A required field on a hidden tab must become visible for the browser to report it.
document.addEventListener("invalid", (e) => {
  const panel = e.target.closest("[data-panel]");
  if (panel?.hidden) showTab(panel.dataset.panel);
}, true);

// Command palette (Ctrl+K).
const palette = document.getElementById("palette");
function openPalette() {
  if (!palette || palette.open) return;
  palette.showModal();
  const input = palette.querySelector("input");
  input.value = "";
  searchPalette();
  input.focus();
}
let paletteTimer, paletteRequest = 0;
async function searchPalette() {
  const current = ++paletteRequest;
  const input = palette.querySelector("input");
  const response = await fetch(`${document.body.dataset.base}/search?q=${encodeURIComponent(input.value)}`);
  if (!response.ok || current !== paletteRequest) return;
  const results = await response.json();
  const list = palette.querySelector(".aa-results");
  list.replaceChildren(...results.map(({ title, group, url }, i) => {
    const link = Object.assign(document.createElement("a"), { href: url, textContent: title });
    link.append(Object.assign(document.createElement("small"), { textContent: group }));
    link.classList.toggle("active", i === 0);
    return link;
  }));
  if (!results.length) list.textContent = input.dataset.empty;
}
if (palette) {
  palette.addEventListener("input", () => { clearTimeout(paletteTimer); paletteTimer = setTimeout(searchPalette, 150); });
  palette.addEventListener("click", (e) => { if (e.target === palette) palette.close(); });
  palette.addEventListener("keydown", (e) => {
    const links = [...palette.querySelectorAll(".aa-results a")];
    const index = links.findIndex((link) => link.classList.contains("active"));
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = (index + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length;
      links.forEach((link, i) => link.classList.toggle("active", i === next));
      links[next]?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      links[index]?.click();
    }
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
  });
}

// Conditional fields.
function applyConditions() {
  document.querySelectorAll("[data-show-if]").forEach((row) => {
    const controls = [...document.getElementsByName(row.dataset.showIf)];
    const control = controls.find((c) => c.type === "checkbox") ?? controls[0];
    if (!control) return;
    const value = control.type === "checkbox" ? (control.checked ? "1" : "0") : control.value;
    row.hidden = !JSON.parse(row.dataset.values).includes(value);
  });
}
document.addEventListener("change", applyConditions);
applyConditions();

// Drag and drop ordering.
let dragged = null;
document.querySelectorAll("tbody[data-sortable]").forEach((body) => {
  body.querySelector(".aa-handle").addEventListener("dragstart", (e) => {
    dragged = body;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", body.dataset.id);
  });
  body.addEventListener("dragover", (e) => {
    if (!dragged || dragged === body) return;
    e.preventDefault();
    const box = body.getBoundingClientRect();
    body.parentElement.insertBefore(dragged, e.clientY < box.top + box.height / 2 ? body : body.nextSibling);
  });
  body.addEventListener("drop", (e) => {
    e.preventDefault();
    const form = document.getElementById("reorder");
    document.querySelectorAll("tbody[data-sortable]").forEach((row) =>
      form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "id", value: row.dataset.id })));
    form.requestSubmit();
  });
});

// Charts: colors follow the theme.
const charts = [];
function drawCharts() {
  if (typeof Chart === "undefined") return;
  charts.splice(0).forEach((chart) => chart.destroy());
  const style = getComputedStyle(document.documentElement);
  const colors = [600, 400, 800, 300, 700, 200].map((n) => style.getPropertyValue(`--color-primary-${n}`).trim());
  Chart.defaults.color = style.getPropertyValue("--color-base-400").trim();
  Chart.defaults.borderColor = "rgba(128, 128, 128, .15)";
  document.querySelectorAll("canvas[data-chart]").forEach((canvas) => {
    const { type, labels, datasets } = JSON.parse(canvas.dataset.chart);
    const round = type === "pie" || type === "doughnut";
    charts.push(new Chart(canvas, {
      type,
      data: {
        labels,
        datasets: datasets.map((set, i) => ({
          backgroundColor: round ? colors : colors[i % colors.length],
          borderColor: round ? "transparent" : colors[i % colors.length],
          borderRadius: 6,
          ...set,
        })),
      },
      options: { maintainAspectRatio: false, plugins: { legend: { display: round || datasets.length > 1 } } },
    }));
  });
}
drawCharts();
document.addEventListener("click", (e) => { if (e.target.closest("[data-theme]")) drawCharts(); });

// Rich text: formatting only, no attachments.
document.addEventListener("trix-file-accept", (e) => e.preventDefault());

// Tag inputs: chips backed by a hidden textarea, one tag per line.
function initTags(box) {
  const store = box.querySelector("textarea");
  const list = box.querySelector("[data-tag-list]");
  const input = box.querySelector("input");
  const tags = store.value.split("\n").map((t) => t.trim()).filter(Boolean);
  const draw = () => {
    store.value = tags.join("\n");
    list.replaceChildren(...tags.map((tag, i) => {
      const chip = Object.assign(document.createElement("span"), { className: "aa-chip bg-base-100 rounded-default text-important dark:bg-base-800", textContent: tag });
      if (input) {
        const remove = Object.assign(document.createElement("button"), { type: "button", textContent: "✕", ariaLabel: box.dataset.remove });
        remove.addEventListener("click", () => { tags.splice(i, 1); draw(); });
        chip.append(remove);
      }
      return chip;
    }));
  };
  const add = () => {
    const value = input.value.trim();
    if (value && !tags.includes(value)) tags.push(value);
    input.value = "";
    draw();
  };
  input?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); }
  });
  input?.addEventListener("blur", add);
  draw();
}
document.querySelectorAll(".aa-tags").forEach(initTags);

// Slug: follows its source until edited by hand.
const slugify = (text) => {
  const ru = { а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "ts", ч: "ch", ш: "sh", щ: "sch", ъ: "", ы: "y", ь: "", э: "e", ю: "yu", я: "ya" };
  return [...text.toLowerCase()].map((c) => ru[c] ?? c).join("").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
};
document.querySelectorAll("[data-slug-from]").forEach((slug) => {
  const source = document.getElementsByName(slug.dataset.slugFrom)[0];
  if (!source || slug.value) return;
  let manual = false;
  slug.addEventListener("input", () => (manual = slug.value !== ""));
  source.addEventListener("input", () => { if (!manual) slug.value = slugify(source.value); });
});

// Sliders and collapsible sections.
document.addEventListener("input", (e) => {
  if (e.target.matches(".aa-slider")) e.target.nextElementSibling.textContent = e.target.value;
});
document.querySelectorAll("[data-collapsible]").forEach((section) => {
  const body = section.querySelector("[data-body]");
  body.hidden = body.hasAttribute("data-collapsed") && !body.querySelector(".errors");
  section.querySelector("[data-collapse]")?.addEventListener("click", () => (body.hidden = !body.hidden));
});
document.addEventListener("invalid", (e) => {
  const body = e.target.closest("[data-body]");
  if (body) body.hidden = false;
}, true);
// A date preset replaces the manual range and the other way round.
document.addEventListener("change", (e) => {
  const sheet = e.target.closest("#filters");
  if (!sheet || !/_(preset|from|to)$/.test(e.target.name)) return;
  const prefix = e.target.name.replace(/_(preset|from|to)$/, "");
  if (e.target.name.endsWith("_preset")) {
    sheet.querySelectorAll(`[name="${prefix}_from"], [name="${prefix}_to"]`).forEach((i) => (i.value = ""));
  } else {
    sheet.querySelectorAll(`[name="${prefix}_preset"]`).forEach((i) => (i.checked = false));
  }
});

// Warn before leaving a page with unsaved edits.
let dirty = false;
const guarded = (e) => e.target.closest?.("[data-guard]") && !e.target.matches("[name=id], [name=action], [data-check-all]");
document.addEventListener("input", (e) => { if (guarded(e)) dirty = true; });
document.addEventListener("change", (e) => { if (guarded(e)) dirty = true; });
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-guard] .picker button, [data-guard] [data-add-row], [data-guard] .aa-tags button")) dirty = true;
});
document.addEventListener("submit", (e) => { if (!e.defaultPrevented) dirty = false; });
window.addEventListener("beforeunload", (e) => { if (dirty) e.preventDefault(); });

// Column chooser and saved views, remembered in this browser.
const tools = document.querySelector("[data-list-tools]");
if (tools) {
  const slug = tools.dataset.listTools;
  const read = (key) => { try { return JSON.parse(localStorage.getItem(`aa-${key}-${slug}`)) ?? []; } catch { return []; } };
  const write = (key, value) => localStorage.setItem(`aa-${key}-${slug}`, JSON.stringify(value));
  const hidden = new Set(read("hidden"));
  const apply = () => document.querySelectorAll("[data-col]").forEach((cell) => (cell.hidden = hidden.has(cell.dataset.col)));
  tools.querySelectorAll("[data-column]").forEach((box) => {
    box.checked = !hidden.has(box.dataset.column);
    box.addEventListener("change", () => {
      hidden[box.checked ? "delete" : "add"](box.dataset.column);
      write("hidden", [...hidden]);
      apply();
    });
  });
  apply();

  const list = tools.querySelector("[data-saved-views]");
  const draw = () => list.replaceChildren(...read("views").map(({ name, query }, i) => {
    const row = Object.assign(document.createElement("div"), { className: "flex items-center gap-2 px-2 py-1" });
    const link = Object.assign(document.createElement("a"), { href: `${location.pathname}?${query}`, textContent: name, className: "grow" });
    const remove = Object.assign(document.createElement("button"), { type: "button", textContent: "✕", ariaLabel: "✕" });
    remove.addEventListener("click", () => { write("views", read("views").filter((_, j) => j !== i)); draw(); });
    row.append(link, remove);
    return row;
  }));
  tools.querySelector("[data-save-view]").addEventListener("click", () => {
    const name = prompt(tools.dataset.saveLabel);
    if (name) { write("views", [...read("views"), { name, query: tools.dataset.query }]); draw(); }
  });
  draw();
}
