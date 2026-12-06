// Draw the normalized report. Edges refer to actor and target roles, including
// receive operations and notifications whose target is itself a task.
function createWorkloadGraph(report, root, openNode, linkRecord) {
  "use strict";
  const find = (id) => root.querySelector("#" + id);
  const search = find("graph-search");
  const evidence = find("graph-evidence");
  const viewport = find("graph-viewport");
  const counts = find("graph-counts");
  const details = find("graph-details");
  const nodeHeight = 48;
  const spacing = 76;
  const nodes = new Map();
  const connections = new Map();
  const visibleMarks = new Map();
  let visibleNodes = [];
  let edges = [];
  let selected;
  let drawn = false;
  let zoom = null;
  let width, height, nodeWidth, gap, availableWidth;
  const lower = (s) => String(s ?? "").toLowerCase();
  const pretty = (s) => String(s ?? "").replaceAll("_", " ");
  const number = (n) => n.toLocaleString();
  const units = (n, singular, plural = singular + "s") => number(n) + " " + (n === 1 ? singular : plural);
  const shorten = (text, limit) => text.length > limit ? text.slice(0, limit - 1) + "…" : text;

  function html(tag, text, className = "") {
    const item = document.createElement(tag);
    item.textContent = text;
    item.className = className;
    return item;
  }
  function button(text, event) {
    const item = html("button", text, "entity-link");
    item.type = "button";
    item.addEventListener("click", event);
    return item;
  }
  function svg(tag, attrs = {}, text = null) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attrs)) element.setAttribute(name, value);
    if (text !== null) element.textContent = text;
    return element;
  }
  function addNode(data, kind, synthetic = false) {
    const node = {...data, group: kind, synthetic, role: kind === "object" ? "resource" : "other"};
    node.search = lower([node.label, node.subtitle, node.kind, node.id].join(" "));
    nodes.set(node.id, node);
    return node;
  }
  for (const actor of report.tasks) addNode(actor, "task");
  for (const object of report.objects) addNode(object, "object");
  function endpoint(id, row, actor) {
    if (nodes.has(id)) return nodes.get(id);
    // Absence of identity is local to this operand of this evidence record.
    const at = report.links[row].details?.operation_site;
    const caller = actor && report.links[row].details?.operation_site_details?.caller;
    const site = Number.isSafeInteger(at) ? " · 0x" + at.toString(16) : "";
    return addNode({
      id: "missing-" + (actor ? "actor-" : "target-") + row,
      label: caller || (actor ? "Unresolved actor" : "Unresolved target"),
      subtitle: caller ? "Task unresolved" + site : "Relationship record " + (row + 1), kind: "unknown"
    }, "unknown", true);
  }
  // These are display roles for linked or observed API uses, independent of
  // whether a call succeeded. A semaphore may use the same ABI as a data queue.
  const dataKinds = new Set(["queue", "message_queue", "pipe", "stream_buffer", "message_buffer", "batching_stream_buffer"]);
  const sends = new Set(["send", "send_front", "overwrite", "write"]);
  const receives = new Set(["receive", "read", "peek"]);
  const controls = new Set((
    "create delete register_name unregister reset purge flush add_to_set remove_from_set select " +
    "send_completed receive_completed next_message_length spaces_available bytes_available messages_waiting " +
    "acquire release give take give_with_ceiling allocate release_allocation prioritize info_get " +
    "activate deactivate start stop change sync wait notify clear_bits post_bits"
  ).split(" "));
  function operationRole(record, target) {
    const action = record.action;
    if (sends.has(action) || receives.has(action)) {
      if (target.group === "object" && dataKinds.has(target.kind)) {
        return sends.has(action) ? "producer" : "consumer";
      }
      return "other";
    }
    const queryOrControl = /^(get|set|is|notify|request|wait)_/.test(action);
    return queryOrControl || controls.has(action) ? "control" : "other";
  }

  const actorRoles = new Map();
  function noteRole(node, role) {
    if (!actorRoles.has(node)) actorRoles.set(node, new Set());
    actorRoles.get(node).add(role);
  }
  report.links.forEach((record, i) => {
    const source = endpoint(record.task, i, true);
    const target = endpoint(record.object ?? record.targetTask, i, false);
    if (!(source.synthetic && target.synthetic)) {
      const role = operationRole(record, target);
      noteRole(source, role);
      if (target.group === "task" && role === "control") noteRole(target, "control");
    }
    const id = JSON.stringify([source.id, target.id]);
    if (!connections.has(id)) connections.set(id, {id, source, target, records: []});
    connections.get(id).records.push(record);
  });

  // Classify once from the full report. Filtering must never turn a relay
  // into an apparent producer-only task or promote a query into data traffic.
  for (const [actor, roles] of actorRoles) {
    if (roles.has("producer") && roles.has("consumer")) actor.role = "mixed";
    else if (roles.has("producer")) actor.role = "producer";
    else if (roles.has("consumer")) actor.role = "consumer";
    else if (roles.has("control")) actor.role = "control";
  }

  function filterGraph() {
    const term = lower(search.value.trim());
    const category = evidence.value;
    const included = new Set();
    edges = [];
    for (const pair of connections.values()) {
      const endpointMatch = pair.source.search.includes(term) || pair.target.search.includes(term);
      const records = pair.records.filter((record) => (!category || record.category === category) &&
        (endpointMatch || lower([record.action, pretty(record.action), record.evidence, record.category].join(" ")).includes(term)));
      if (!records.length) continue;
      const categories = new Set(records.map((r) => r.category));
      // On a busy connection keep the data operation visible before its status queries.
      const dataAction = (r) => ["producer", "consumer"].includes(operationRole(r, pair.target));
      const actions = [...new Set([...records.filter(dataAction), ...records.filter((r) => !dataAction(r))]
        .map((r) => pretty(r.action)))];
      edges.push({...pair, records, category: categories.size === 1 ? records[0].category : "mixed",
        action: actions.join(", ")});
      included.add(pair.source);
      included.add(pair.target);
    }
    visibleNodes = [...nodes.values()].filter((node) => included.has(node) ||
      (!category && !node.synthetic && node.search.includes(term)));
  }

  const names = {producer: "Producers", resource: "Resources", consumer: "Consumers",
    control: "Control", mixed: "Produce and consume", other: "Other and unresolved"};

  function positions() {
    const adjacency = new Map(visibleNodes.map((node) => [node, new Set()]));
    for (const {source, target} of edges) {
      adjacency.get(source).add(target);
      adjacency.get(target).add(source);
    }
    const seen = new Set();
    const components = [];
    for (const seed of visibleNodes) {
      if (seen.has(seed)) continue;
      const component = [seed];
      seen.add(seed);
      for (let i = 0; i < component.length; i++) {
        for (const neighbour of adjacency.get(component[i])) {
          if (seen.has(neighbour)) continue;
          seen.add(neighbour);
          component.push(neighbour);
        }
      }
      components.push(component);
    }
    components.sort((a, b) => b.length - a.length);
    const ordered = components.flat();
    const byRole = (role) => ordered.filter((n) => n.role === role);
    const lanes = ["producer", "resource", "consumer"].filter((role) => byRole(role).length);
    const top = byRole("control");
    const mixed = byRole("mixed");
    const other = byRole("other");
    const cols = Math.max(lanes.length, Math.min(3, Math.max(top.length, mixed.length)), Math.min(2, other.length), 1);
    const compact = availableWidth <= 510;
    const margin = compact ? 10 : 24;
    nodeWidth = Math.min(200, Math.max(78, Math.floor((availableWidth - margin * 2) / (cols + .48 * (cols - 1)))));
    gap = cols > 1 ? Math.min(130, Math.max(18, (availableWidth - margin * 2 - nodeWidth * cols) / (cols - 1))) : 60;
    width = 2 * margin + nodeWidth * cols + gap * (cols - 1);
    const xAt = (index, count) => count === 1 ? (width - nodeWidth) / 2 :
      margin + index * (width - margin * 2 - nodeWidth) / (count - 1);
    const points = new Map(), headings = [];
    let y = 10;
    function heading(role, x) {
      headings.push({role, x, y: y + 13});
    }
    function band(role, list, columns) {
      if (!list.length) return;
      heading(role, margin);
      y += 26;
      for (let i = 0; i < list.length; i++) {
        const row = Math.floor(i / columns);
        const count = Math.min(columns, list.length - row * columns);
        points.set(list[i], {x: xAt(i % columns, count), y: y + row * spacing, band: role});
      }
      y += (Math.ceil(list.length / columns) - 1) * spacing + nodeHeight + 24;
    }
    band("control", top, cols);
    lanes.forEach((role, i) => heading(role, xAt(i, lanes.length)));
    const rail = y + 24;
    if (lanes.length) y += 32;
    for (const component of components) {
      const columns = lanes.map((role) => component.filter((n) => n.role === role));
      const rows = Math.max(0, ...columns.map((col) => col.length));
      if (!rows) continue;
      columns.forEach((column, index) => {
        column.forEach((node, i) => points.set(node, {x: xAt(index, lanes.length),
          y: y + i * spacing, band: "flow"}));
      });
      y += rows * spacing;
    }
    band("mixed", mixed, cols);
    band("other", other, Math.min(2, cols));
    height = y;
    return {points, headings, rail};
  }

  const scene = svg("svg", {id: "graph-scene", role: "group", "aria-label": "Workload relationships"});
  function mark(tagClass, id, title, attributes) {
    const g = svg("g", {class: tagClass, tabindex: 0, role: "button", "aria-label": title, ...attributes});
    g.append(svg("title", {}, title));
    visibleMarks.set(id, g);
    g.addEventListener("click", () => choose(id));
    g.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        choose(id);
      }
    });
    return g;
  }
  const measure = document.createElement("canvas").getContext("2d");
  const fontFamily = getComputedStyle(root).getPropertyValue("--sans");
  function cardLabel(label) {
    measure.font = "620 13px " + fontFamily;
    const room = nodeWidth - 18;
    if (measure.measureText(label).width <= room) return label;
    // Measure with the card font so a distinguishing suffix like FromISR
    // still fits the actual glyph widths in the user's offline browser.
    let lo = 0, hi = Math.min(label.length - 1, room);
    const clipped = (n) => label.slice(0, Math.ceil(n / 2)) + "…" + label.slice(label.length - Math.floor(n / 2));
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (measure.measureText(clipped(mid)).width <= room) lo = mid;
      else hi = mid - 1;
    }
    return clipped(lo);
  }
  function nodeMark(node, p) {
    const label = node.label;
    const g = mark("graph-node", node.id, label + " · " + node.subtitle, {
      "data-node-id": node.id, "data-kind": node.group, "data-role": node.role, transform: "translate(" + p.x + "," + p.y + ")"
    });
    const text = svg("g", {"clip-path": "url(#graph-card-text)"});
    text.append(svg("text", {class: "graph-node-label", x: 9, y: 20}, cardLabel(label)),
      svg("text", {class: "graph-node-note", x: 9, y: 37}, shorten(node.subtitle, Math.floor((nodeWidth - 18) / 5.8))));
    g.append(svg("rect", {class: "graph-node-body", width: nodeWidth, height: nodeHeight, rx: 7}), text);
    return g;
  }
  function edgeDescription(edge) {
    return edge.source.label + " → " + edge.target.label + " · " + edge.action + " · " +
      edge.category + " · " + units(edge.records.length, "record");
  }
  function edgeMark(edge, source, target, lane, labels, rail) {
    const sy = source.y + nodeHeight / 2;
    const ty = target.y + nodeHeight / 2;
    const g = mark("graph-edge", edge.id, edgeDescription(edge), {
      "data-source": edge.source.id, "data-target": edge.target.id,
      "data-category": edge.category, "data-record-count": edge.records.length
    });
    let d, lx, ly;
    const left = source.x - target.x > .5;
    const start = left ? source.x : source.x + nodeWidth;
    const end = left ? target.x + nodeWidth : target.x;
    if (Math.abs(source.x - target.x) < 1) {
      // Use the inside gutter for self-links and same-column connections.
      const side = source.x < (width - nodeWidth) / 2 ? 1 : -1;
      const border = side > 0 ? source.x + nodeWidth : source.x;
      const room = side > 0 ? width - border : border;
      const control = border + side * Math.min(room - 2, gap * .85, 24 + (lane % 4) * 8);
      if (edge.source === edge.target) {
        d = `M ${border},${sy-9} C ${control},${sy-35} ${control},${sy+35} ${border},${sy+9}`;
      } else {
        d = `M ${border},${sy} C ${control},${sy} ${control},${ty} ${border},${ty}`;
      }
    } else if (source.band === "flow" && target.band === "flow" &&
               Math.abs(source.x - target.x) > (nodeWidth + gap) * 1.6) {
      // A notification can jump between the two actor lanes. Pass it above
      // the data path so the edge never runs underneath the resource card.
      const offset = (left ? -1 : 1) * gap / 3;
      d = `M ${start},${sy} H ${start+offset} V ${rail} H ${end-offset} V ${ty} H ${end}`;
    } else {
      lx = (start + end) / 2;
      ly = (sy + ty) / 2 - 5;
      d = `M ${start},${sy} C ${lx},${sy} ${lx},${ty} ${end},${ty}`;
    }
    g.append(svg("path", {class: "graph-edge-hit", d, fill: "none"}),
      svg("path", {class: "graph-edge-line", d, fill: "none", "marker-end": "url(#arrow-" + edge.category + ")"}));
    // Crossing labels compete for the same space. The complete description
    // remains on each focusable path and in the selection panel.
    const labelKey = Math.round(lx / 24) + "," + Math.round(ly / 16);
    if (lx !== undefined && gap >= 45 && !labels.has(labelKey)) {
      labels.add(labelKey);
      const labelLimit = Math.max(4, Math.floor((gap - 10) / 6.7));
      const suffix = edge.records.length > 1 ? " ×" + number(edge.records.length) : "";
      const label = shorten(edge.action, Math.max(2, labelLimit - suffix.length)) + suffix;
      g.append(svg("text", {class: "graph-edge-label", x: lx, y: ly, "text-anchor": "middle"}, label));
    }
    return g;
  }
  function arrowheads() {
    const defs = svg("defs");
    const clip = svg("clipPath", {id: "graph-card-text"});
    clip.append(svg("rect", {x: 3, width: nodeWidth - 8, height: nodeHeight}));
    defs.append(clip);
    for (const type of ["direct", "observed", "candidate", "unresolved", "mixed"]) {
      const arrow = svg("marker", {id: "arrow-" + type, viewBox: "0 0 10 10", refX: 9,
        refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse"});
      arrow.append(svg("path", {d: "M 0 1 L 9 5 L 0 9 z", fill: "var(--" + type + ")"}));
      defs.append(arrow);
    }
    return defs;
  }

  function size() {
    if (!visibleNodes.length) return;
    const scale = zoom ?? Math.min(1.3, viewport.clientWidth / width);
    scene.setAttribute("width", width * scale);
    scene.setAttribute("height", height * scale);
  }
  function changeZoom(factor) {
    if (!visibleNodes.length) return;
    const current = scene.getBoundingClientRect().width / width;
    zoom = Math.min(4, Math.max(.1, current * factor));
    size();
  }

  function describeObject(node, uses) {
    const block = html("div", "", "graph-object-use");
    const {caller, attributes = {}} = node.details;
    const parts = [];
    if (Number.isInteger(attributes.length) && Number.isInteger(attributes.item_size_bytes)) {
      parts.push(units(attributes.length, "entry", "entries") + " × " + number(attributes.item_size_bytes) + " B");
    }
    if (caller) parts.push("Creation site in " + caller);
    if (parts.length) block.append(html("p", parts.join(" · "), "subline"));
    const checks = (node.details.handle_checks ?? []).filter((check) => check.kind === "null_check");
    if (checks.length) {
      const locations = checks.slice(0, 3).map((check) => "0x" + check.site.toString(16));
      if (checks.length > locations.length) locations.push("+" + (checks.length - locations.length) + " more");
      block.append(html("p", "Handle checked for null at " + locations.join(", ") + "."));
    }
    const callers = new Map();
    for (const edge of uses) {
      for (const record of edge.records) {
        if (record.action === "create") continue;
        const callerSite = record.details.operation_site_details;
        const key = record.task ?? callerSite?.caller_pc ?? edge.source.id;
        if (!callers.has(key)) {
          const label = record.task ? edge.source.label : (callerSite?.caller ? callerSite.caller + " (task unresolved)" : "Unresolved actor");
          callers.set(key, {label, actions: new Set()});
        }
        const candidate = record.category === "candidate" || record.details.evidence?.handle_resolution?.endsWith("_candidate");
        callers.get(key).actions.add(pretty(record.action) + (candidate ? " (candidate)" : ""));
      }
    }
    if (!callers.size) block.append(html("p", "No RTOS API use linked to this object after creation."));
    const rows = [...callers.values()];
    for (const {label, actions} of rows.slice(0, 5)) {
      const line = html("p", "");
      line.append(html("strong", label), document.createTextNode(" · " + [...actions].join(", ")));
      block.append(line);
    }
    if (rows.length > 5) block.append(html("p", units(rows.length - 5, "additional caller") + " in the graph.", "subline"));
    return block;
  }

  function renderDetails() {
    const node = visibleNodes.find((item) => item.id === selected);
    const edge = edges.find((item) => item.id === selected);
    const incident = node ? edges.filter((item) => item.source === node || item.target === node) : [];
    const related = new Set();
    for (const item of edge ? [edge] : incident) {
      related.add(item.id);
      related.add(item.source.id);
      related.add(item.target.id);
    }
    for (const [id, element] of visibleMarks) {
      element.classList.toggle("is-selected", id === selected);
      element.classList.toggle("is-muted", !!selected && id !== selected && !related.has(id));
      element.setAttribute("aria-pressed", String(id === selected));
    }
    details.replaceChildren();
    if (!node && !edge) {
      if (report.mode === "static" && !search.value.trim() && !evidence.value && report.objects.length) {
        details.append(html("h3", "Object use"));
        const uses = new Map(report.objects.map((object) => [object.id, []]));
        for (const item of edges) uses.get(item.target.id)?.push(item);
        for (const object of report.objects.slice(0, 5)) {
          details.append(button(object.label, () => choose(object.id)), describeObject(object, uses.get(object.id)));
        }
        if (report.objects.length > 5) details.append(html("p", "Showing 5 of " + number(report.objects.length) +
          " objects. Search the graph to find another.", "subline"));
        return;
      }
      details.append(html("h3", "Explore connections"), html("p",
        "Select an item or connection to inspect its evidence. Arrows point from the acting context to the target.",
        "subline"));
      const targets = new Map();
      for (const {target} of edges) {
        if (!target.synthetic) targets.set(target, (targets.get(target) ?? 0) + 1);
      }
      const ranked = [...targets].sort((a, b) => b[1] - a[1]).slice(0, 5);
      if (ranked.length) {
        details.append(html("h4", "Most connected targets"));
        for (const [target, n] of ranked) {
          details.append(button(target.label + " · " + units(n, "connection"), () => choose(target.id)));
        }
      }
      return;
    }
    const heading = html("h3", node ? node.label : edge.source.label + " → " + edge.target.label);
    heading.tabIndex = -1;
    details.append(html("div", node ? pretty(node.kind) : "Connection", "type-label"), heading);
    if (node) {
      details.append(html("p", node.subtitle + (node.synthetic ? "" : " · " + node.id), "subline"));
      if (report.mode === "static" && node.group === "object" && !search.value.trim() && !evidence.value) {
        details.append(describeObject(node, incident));
      }
      if (!node.synthetic) details.append(button("Open in workload", () => openNode(node.id)));
      details.append(html("h4", units(incident.length, "connection")));
    } else {
      details.append(html("p", edge.action + " · " + units(edge.records.length, "relationship record"), "subline"));
      for (const [role, endpoint] of [["Actor", edge.source], ["Target", edge.target]]) {
        details.append(button(role + " · " + endpoint.label, () => choose(endpoint.id)));
      }
    }
    const list = node ? incident : edge.records;
    const container = html("div", "");
    let shown = 0;
    function page() {
      const limit = Math.min(shown + 25, list.length);
      for (; shown < limit; shown++) {
        const item = list[shown];
        const row = node ? button(edgeDescription(item), () => choose(item.id)) : linkRecord(item);
        container.append(row);
      }
      if (shown < list.length) {
        const more = button("Show more", () => { more.remove(); page(); });
        container.append(more);
      }
    }
    page();
    details.append(container);
    details.append(button("Clear selection", () => choose(null)));
  }
  function choose(id) {
    const fromDetails = details.contains(document.activeElement);
    selected = selected === id ? null : id;
    renderDetails();
    if (fromDetails) {
      const heading = details.querySelector("h3");
      heading.tabIndex = -1;
      heading.focus();
    }
  }
  function draw() {
    availableWidth = viewport.clientWidth;
    filterGraph();
    visibleMarks.clear();
    if (visibleNodes.length) {
      const {points, headings, rail} = positions();
      scene.setAttribute("viewBox", `0 0 ${width} ${height}`);
      scene.replaceChildren(arrowheads());
      const labels = new Set();
      edges.forEach((edge, i) => scene.append(edgeMark(edge, points.get(edge.source), points.get(edge.target), i, labels, rail)));
      for (const {role, x, y} of headings) {
        scene.append(svg("text", {class: "graph-lane-label", "data-role": role, x, y}, names[role]));
      }
      for (const [node, point] of points) scene.append(nodeMark(node, point));
      viewport.replaceChildren(scene);
      size();
    } else {
      viewport.replaceChildren(html("p", nodes.size ? "No matching items or connections." : "No actors or objects in this report.", "empty"));
    }
    const records = edges.reduce((n, edge) => n + edge.records.length, 0);
    counts.textContent = [units(visibleNodes.length, "node"), units(edges.length, "connection"), units(records, "relationship record")].join(" · ");
    if (!visibleMarks.has(selected)) selected = null;
    renderDetails();
    drawn = true;
  }
  search.addEventListener("input", draw);
  evidence.addEventListener("change", draw);
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && event.target !== search && selected) choose(null);
  });
  find("graph-zoom-in").addEventListener("click", () => changeZoom(1.25));
  find("graph-zoom-out").addEventListener("click", () => changeZoom(.8));
  find("graph-fit").addEventListener("click", () => {
    if (!visibleNodes.length) return;
    zoom = Math.min(viewport.clientWidth / width, viewport.clientHeight / height, 2);
    size();
    viewport.scrollTo(0, 0);
  });
  function render() {
    if (!drawn || availableWidth !== viewport.clientWidth) draw();
    else size();
  }
  window.addEventListener("resize", () => { if (!root.hidden && drawn) render(); });
  return {render};
}
