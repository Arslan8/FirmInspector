(() => {
  "use strict";

  const report = JSON.parse(document.getElementById("report-data").textContent);
  const byId = (id) => document.getElementById(id);
  const nodes = new Map([...report.tasks, ...report.objects].map((n) => [n.id, n]));
  const objectIds = new Set(report.objects.map((n) => n.id));
  const adjacent = new Map([...nodes.keys()].map((id) => [id, []]));
  for (const link of report.links) {
    for (const id of new Set([link.task, link.object, link.targetTask])) {
      if (adjacent.has(id)) adjacent.get(id).push(link);
    }
  }
  const names = { direct: "Direct", candidate: "Candidate", observed: "Observed", unresolved: "Unresolved" };
  const modes = { static: "Static analysis", observed: "Workload observation", dispatch: "Task dispatch" };
  const actorPlural = report.mode === "observed" ? "Actors" : "Tasks";
  const inventory = { tasks: report.tasks, objects: report.objects };
  const pageSize = 40;
  const normalized = (value) => String(value ?? "").toLowerCase();
  const matches = (text, query) => normalized(text).includes(normalized(query.trim()));
  const pretty = (value) => String(value ?? "").replaceAll("_", " ");
  const label = (value) => {
    const s = pretty(value);
    return s.charAt(0).toUpperCase() + s.slice(1);
  };
  const count = (n) => n.toLocaleString();
  const nodeCategory = (node) => objectIds.has(node.id) ? "object" : "task";
  const entityName = (id, fallback) => nodes.get(id)?.label ?? fallback;
  const getTarget = (link) => link.object ?? link.targetTask ?? null;

  function el(tag, className = "", text = null) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== null) element.textContent = text;
    return element;
  }
  function button(text, className, click) {
    const element = el("button", className, text);
    element.type = "button";
    element.addEventListener("click", click);
    return element;
  }
  function section(heading, n) {
    const box = el("section", "section");
    const title = el("div", "section-title");
    title.append(el("h3", "", heading));
    if (n != null) title.append(el("span", "count", count(n)));
    box.append(title);
    return box;
  }
  function symbol(kind) {
    const icon = el("span", "symbol " + kind);
    icon.setAttribute("aria-hidden", "true");
    return icon;
  }
  function disclosure(title, build, className = "") {
    const details = el("details", className);
    details.append(el("summary", "", title));
    details.addEventListener("toggle", () => {
      if (details.open && details.childElementCount === 1) details.append(build());
    });
    return details;
  }
  function scalar(value, key = "") {
    if (value == null) return "Unknown";
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (Number.isSafeInteger(value) && value >= 0 &&
        /(?:^|_)(?:pc|address|site|sites|entry|tcb|handle)$|^(?:call_path|storage)$/.test(key)) {
      return "0x" + value.toString(16);
    }
    return String(value);
  }
  function fieldContent(key, value) {
    if (value === null || typeof value !== "object") return document.createTextNode(scalar(value, key));
    if (Array.isArray(value)) {
      if (!value.length) return document.createTextNode("None");
      if (value.length <= 12 && value.every((item) => item === null || typeof item !== "object")) {
        return document.createTextNode(value.map((item) => scalar(item, key)).join(" · "));
      }
      return disclosure(count(value.length) + (value.length === 1 ? " record" : " records"), () =>
        paginated(value, (item) => {
          const line = el("div", "field-record");
          line.append(item && typeof item === "object" && !Array.isArray(item)
            ? fields(Object.entries(item)) : fieldContent(key, item));
          return line;
        }, "Show more records"));
    }
    const entries = Object.entries(value);
    if (!entries.length) return document.createTextNode("None");
    // Queue dimensions and return outcomes fit inline. For richer values,
    // reveal the provenance on demand without dumping the underlying JSON.
    if ((key === "attributes" || key === "outcomes") &&
        entries.every(([, item]) => item === null || typeof item !== "object")) return fields(entries);
    const summary = Object.hasOwn(value, "value") && typeof value.value !== "object"
      ? scalar(value.value) : "View fields";
    return disclosure(summary, () => fields(entries));
  }
  function fields(entries) {
    const list = el("dl", "fields");
    for (const [key, value] of entries) {
      const row = el("div", "field");
      const dd = el("dd");
      dd.append(fieldContent(key, value));
      row.append(el("dt", "", /^[a-z0-9_]+$/.test(key) ? label(key) : key), dd);
      list.append(row);
    }
    return list;
  }
  function badge(category) {
    return el("span", "badge " + category, names[category] ?? label(category));
  }
  function bestNode(list) {
    return list.find((node) => adjacent.get(node.id).some((link) => getTarget(link) && link.task &&
      (node.kind !== "startup" && node.kind !== "exception"))) ?? list[0];
  }

  const state = {
    view: "workload",
    kind: report.tasks.length || !report.objects.length ? "tasks" : "objects",
    selected: null, entityLimit: pageSize, linkLimit: pageSize
  };
  const views = ["workload", "graph", "relations", "details"];
  const defaultView = report.links.length ? "graph" : "workload";
  let graph;

  function selectView(view, updateLocation = true) {
    state.view = view;
    for (const tab of byId("views").querySelectorAll("button")) {
      if (tab.dataset.view === view) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    }
    for (const name of views) byId(name + "-view").hidden = name !== view;
    if (view === "graph") {
      graph ??= createWorkloadGraph(report, byId("graph-view"), openNode, linkRecord);
      graph.render();
    }
    if (view === "relations") renderLinks();
    if (view === "details") renderFacts();
    if (updateLocation && location.hash !== "#" + view) location.hash = view;
  }
  function openNode(id) {
    const node = nodes.get(id);
    if (!node) return;
    state.kind = objectIds.has(id) ? "objects" : "tasks";
    state.selected = id;
    byId("entity-search").value = "";
    state.entityLimit = pageSize;
    selectView("workload");
    renderInventory();
    renderInspector(true);
  }
  function nodeButton(id, fallback) {
    if (!nodes.has(id)) return el("span", "subline", fallback);
    return button(nodes.get(id).label, "entity-link", () => openNode(id));
  }
  function empty(text) { return el("p", "empty", text); }

  function renderInventory() {
    const isTasks = state.kind === "tasks";
    byId("list-tasks").setAttribute("aria-pressed", String(isTasks));
    byId("list-objects").setAttribute("aria-pressed", String(!isTasks));
    const search = byId("entity-search");
    search.placeholder = isTasks ? "Find " + (actorPlural === "Actors" ? "an actor" : "a task") : "Find an object";
    const matchesSearch = inventory[state.kind].filter((node) =>
      matches([node.label, node.subtitle, node.kind, node.id].join(" "), search.value));
    const selected = nodes.get(state.selected);
    if (!selected || !matchesSearch.includes(selected)) state.selected = bestNode(matchesSearch)?.id ?? null;
    const content = document.createDocumentFragment();
    const visible = matchesSearch.slice(0, state.entityLimit);
    // A useful first connection can be well down a large registration list.
    if (state.selected && !visible.includes(nodes.get(state.selected))) visible.unshift(nodes.get(state.selected));
    for (const node of visible) {
      const item = button("", "entity-btn", () => {
        if (state.selected !== node.id) {
          state.selected = node.id;
          for (const peer of byId("entities").querySelectorAll("[aria-current]")) peer.removeAttribute("aria-current");
          item.setAttribute("aria-current", "true");
        }
        renderInspector(true);
      });
      if (node.id === state.selected) item.setAttribute("aria-current", "true");
      const title = el("span", "entity-text");
      title.append(el("strong", "", node.label), el("small", "", node.subtitle));
      const n = adjacent.get(node.id).length;
      const uses = el("span", "entity-count", count(n));
      uses.setAttribute("aria-label", count(n) + " relationships");
      item.append(symbol(nodeCategory(node)), title, uses);
      content.append(item);
    }
    if (!matchesSearch.length) content.append(empty(search.value ? "No matching entries." : "No entries in this report."));
    if (matchesSearch.length > state.entityLimit) {
      content.append(button("Show more entries", "more", () => { state.entityLimit += pageSize; renderInventory(); }));
    }
    byId("entities").replaceChildren(content);
  }

  function linkRecord(link) {
    const row = el("div", "link-record");
    const summary = el("div", "record-summary");
    summary.append(el("span", "action", pretty(link.action)), badge(link.category));
    const loc = link.details?.operation_site;
    if (Number.isSafeInteger(loc) && loc >= 0) summary.append(el("span", "entity-count", "0x" + loc.toString(16)));
    row.append(summary);
    const caller = link.details?.operation_site_details?.caller || link.details?.caller;
    if (caller) row.append(el("p", "subline", caller + (!link.task ? " · Task unresolved" : "")));
    row.append(disclosure(link.evidence || "Evidence details", () => fields(Object.entries(link.details))));
    return row;
  }
  function paginated(list, make, caption) {
    const container = el("div");
    let shown = 0;
    function next() {
      const limit = Math.min(list.length, shown + pageSize);
      for (; shown < limit; shown++) container.append(make(list[shown]));
      if (shown < list.length) {
        const more = button(caption, "more", () => { more.remove(); next(); });
        container.append(more);
      }
    }
    next();
    return container;
  }

  function focalMap(node, peers) {
    const panel = section("Relationship map");
    panel.classList.add("map-section");
    // Direction here denotes actor and operand, including when the actor reads
    // from an object. The lines intentionally do not depict payload flow.
    for (const incoming of [true, false]) {
      const branchList = peers.filter((p) => p.incoming === incoming);
      if (!branchList.length) continue;
      // Put identified program actors ahead of boot and unresolved contexts.
      branchList.sort((a, b) => {
        const rank = (p) => p.id == null ? 2 : ["startup", "unknown"].includes(nodes.get(p.id)?.kind) ? 1 : 0;
        return rank(a) - rank(b);
      });
      const figure = el("figure", "map-figure");
      const cap = el("figcaption", "map-caption");
      cap.append(el("span", "", "Actor"), el("span", "", "Target"));
      const tree = el("div", "map-tree " + (incoming ? "incoming" : "outgoing"));
      const focus = el("div", "map-focus");
      const focalNode = el("div", "map-node focal");
      focalNode.append(el("small", "", objectIds.has(node.id) ? "Selected object" : "Selected " + label(node.kind || "task").toLowerCase()),
        el("strong", "", node.label));
      focus.append(focalNode);
      const branches = el("ul", "map-branches");
      if (incoming) tree.append(branches, focus);
      else tree.append(focus, branches);
      figure.append(cap, tree);
      const controls = el("div", "map-controls");
      const perPage = 5;
      let page = 0;
      function draw() {
        const fragment = document.createDocumentFragment();
        const start = page * perPage;
        for (const peer of branchList.slice(start, start + perPage)) {
          const row = el("li", "map-branch");
          const other = nodes.get(peer.id);
          const neighbour = other ? button(other.label, "map-node map-neighbour", () => openNode(peer.id))
            : el("div", "map-node map-neighbour unknown", peer.incoming ? "Unresolved actor" : "Unresolved target");
          const actions = [...new Set(peer.links.map((l) => pretty(l.action)))];
          const wire = el("span", "map-wire");
          const actionText = actions.slice(0, 2).join(" · ") + (actions.length > 2 ? " +" + (actions.length - 2) : "");
          const tag = el("span", "wire-text");
          tag.append(el("span", "", actionText));
          tag.title = actions.join(" · ");
          const categories = [...new Set(peer.links.map((l) => l.category))];
          if (categories.includes("candidate") || categories.includes("unresolved")) {
            tag.append(el("small", "wire-quality", categories.map((category) => names[category]).join(" / ")));
            wire.classList.add("qualified");
          }
          wire.append(tag);
          if (incoming) row.append(neighbour, wire);
          else row.append(wire, neighbour);
          fragment.append(row);
        }
        branches.replaceChildren(fragment);
        if (branchList.length > perPage) {
          const prev = button("Previous", "more", () => { page--; draw(); });
          const next = button("Next", "more", () => { page++; draw(); });
          prev.disabled = page === 0;
          next.disabled = start + perPage >= branchList.length;
          controls.replaceChildren(el("span", "subline", (start + 1) + "–" + Math.min(start + perPage, branchList.length) +
            " of " + count(branchList.length) + " connections"), prev, next);
        }
      }
      draw();
      if (branchList.length > perPage) figure.append(controls);
      panel.append(figure);
    }
    return panel;
  }

  function renderInspector(moveFocus = false) {
    const inspector = byId("inspector");
    const node = nodes.get(state.selected);
    if (!node) {
      inspector.replaceChildren(empty(byId("entity-search").value ? "No item matches the search." : "No item is available to inspect."));
      return;
    }
    const header = el("div", "inspector-head");
    const title = el("h2", "", node.label);
    title.tabIndex = -1;
    const type = objectIds.has(node.id) ? "Object" : label(node.kind || "task");
    header.append(el("div", "type-label", type), title, el("p", "subline", node.subtitle));
    const links = adjacent.get(node.id);
    const peers = new Map();
    const ownerIsObject = objectIds.has(node.id);
    for (const link of links) {
      const incoming = ownerIsObject || (link.targetTask === node.id && link.task !== node.id);
      const id = incoming ? link.task : getTarget(link);
      const key = (incoming ? "from/" : "to/") + (id ?? "");
      if (!peers.has(key)) peers.set(key, { id, incoming, links: [] });
      peers.get(key).links.push(link);
    }
    const groups = section(links.length ? "Relationship evidence" : "Relationships", links.length);
    if (!links.length) {
      const message = report.mode === "dispatch" ? "Task dispatch reports record context switches. Object use is available in workload observations."
        : "This report contains no relationships for this item.";
      groups.append(empty(message));
    }
    groups.append(paginated([...peers.values()], (peer) => {
      const card = el("article", "peer");
      const head = el("div", "peer-head");
      const peerTitle = el("span", "peer-title");
      const other = nodes.get(peer.id);
      if (peer.incoming && !ownerIsObject) peerTitle.append(el("small", "subline", "From"));
      peerTitle.append(symbol(other ? nodeCategory(other) : "unknown"));
      peerTitle.append(nodeButton(peer.id, peer.incoming ? "Unresolved actor" : "Unresolved target"));
      const actions = [...new Set(peer.links.map((r) => pretty(r.action)))].join(" · ");
      head.append(peerTitle, el("span", "action peer-actions", actions));
      const categories = [...new Set(peer.links.map((r) => r.category))];
      for (const category of categories) head.append(badge(category));
      const n = peer.links.length;
      card.append(head, disclosure("View " + count(n) + (n === 1 ? " relationship" : " relationships"),
        () => paginated(peer.links, linkRecord, "Show more relationships")));
      return card;
    }, "Show more connected items"));
    const content = [header];
    if (peers.size) content.push(focalMap(node, [...peers.values()]));
    inspector.replaceChildren(...content, groups,
      disclosure(type + " attributes", () => fields(Object.entries(node.details)), "info"));
    if (moveFocus) title.focus({ preventScroll: false });
  }

  function renderLinks() {
    const query = byId("link-search").value;
    const category = byId("evidence-filter").value;
    const filtered = report.links.filter((link) => (!category || link.category === category) &&
      matches([entityName(link.task, "Unresolved actor"), entityName(getTarget(link), "Unresolved target"),
        link.action, pretty(link.action), link.evidence, link.category].join(" "), query));
    const block = section("Matching relationships", filtered.length);
    if (filtered.length) {
      const wrap = el("div", "table-scroll");
      const table = el("table", "general-table");
      const thead = table.createTHead().insertRow();
      for (const name of ["Actor", "Action", "Target", "Evidence"]) {
        const th = el("th", "", name);
        th.scope = "col";
        thead.append(th);
      }
      const tbody = table.createTBody();
      for (const link of filtered.slice(0, state.linkLimit)) {
        const tr = tbody.insertRow();
        tr.insertCell().append(nodeButton(link.task, "Unresolved actor"));
        tr.insertCell().append(el("span", "action", pretty(link.action)));
        tr.insertCell().append(nodeButton(getTarget(link), "Unresolved target"));
        const cell = tr.insertCell();
        cell.className = "evidence-cell";
        cell.append(badge(link.category), disclosure(link.evidence || "Details", () => fields(Object.entries(link.details))));
      }
      wrap.append(table);
      block.append(wrap);
      if (filtered.length > state.linkLimit) {
        block.append(button("Show more relationships", "more", () => { state.linkLimit += pageSize; renderLinks(); }));
      }
    } else {
      block.append(empty(report.links.length ? "No relationships match these filters." : "No relationships in this report."));
    }
    byId("all-links").replaceChildren(block);
  }
  function renderFacts() {
    const context = section("Report information");
    context.append(fields([["Source", report.title], ["Report type", modes[report.mode]], ["RTOS", report.family],
      ["Coverage status", pretty(report.status)], ...report.metadata.map(({ label, value }) => [label, value])]));
    const entries = Object.entries(report.configuration);
    const config = section("RTOS configuration", entries.length);
    config.append(entries.length ? fields(entries) : empty("No configuration facts in this report."));
    byId("facts").replaceChildren(context, config);
  }

  document.title = report.title + " · FirmInspector";
  byId("source").textContent = report.title;
  byId("family").textContent = report.family;
  byId("mode").textContent = modes[report.mode];
  byId("status").textContent = label(report.status);
  const warning = /timeout|unsupported|error|incomplete|unavailable|no_identified|unknown/.test(report.status);
  if (warning) {
    byId("status").classList.add("warning");
    const detail = report.metadata.find((r) => r.label === "Status detail")?.value;
    byId("notice").textContent = [label(report.status), detail].filter(Boolean).join(" · ");
    byId("notice").hidden = false;
  }
  if (report.startup_note) {
    byId("notice").append(el("p", "", report.startup_note));
    byId("notice").hidden = false;
  }
  byId("actor-metric").textContent = actorPlural;
  byId("list-tasks").textContent = actorPlural;
  byId("task-count").textContent = count(report.tasks.length);
  byId("object-count").textContent = count(report.objects.length);
  byId("link-count").textContent = count(report.links.length);
  for (const tab of byId("views").querySelectorAll("button")) tab.addEventListener("click", () => selectView(tab.dataset.view));
  for (const kind of ["tasks", "objects"]) {
    byId("list-" + kind).addEventListener("click", () => {
      byId("entity-search").value = "";
      state.kind = kind;
      state.entityLimit = pageSize;
      renderInventory();
      renderInspector();
    });
  }
  byId("entity-search").addEventListener("input", () => { state.entityLimit = pageSize; renderInventory(); renderInspector(); });
  for (const id of ["link-search", "evidence-filter"]) {
    byId(id).addEventListener(id === "link-search" ? "input" : "change", () => { state.linkLimit = pageSize; renderLinks(); });
  }
  renderInventory();
  renderInspector();
  function viewFromLocation() {
    const requested = location.hash.slice(1);
    return views.includes(requested) ? requested : defaultView;
  }
  selectView(viewFromLocation(), false);
  window.addEventListener("hashchange", () => {
    const view = location.hash.slice(1) || defaultView;
    if (views.includes(view) && state.view !== view) selectView(view, false);
  });
})();
