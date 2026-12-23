// Demo page for the Codebase Search API. Plain modules, no build step.
// Everything that comes from the server is put into the page as text, never as HTML.

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined));
  return node;
}

function svg(tag, props = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

// --- talking to the API ---------------------------------------------------------

function parseServerTiming(header) {
  if (!header) return [];
  return header.split(",").map((entry) => {
    const [name, duration] = entry.trim().split(";dur=");
    return { name, ms: Number(duration) };
  });
}

// A server started with CODESEARCH_API_KEY answers 401 until the key is sent.
// The page asks for it once and keeps it for this browser tab only.
const KEY = "codesearch-api-key";

function savedKey() {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null; // storage can be blocked; the key is then asked for again
  }
}

function saveKey(key) {
  try {
    if (key) sessionStorage.setItem(KEY, key);
    else sessionStorage.removeItem(KEY);
  } catch {
    // see savedKey
  }
}

function send(path, options, key) {
  const headers = { ...(options.headers || {}) };
  if (key) headers.Authorization = `Bearer ${key}`;
  return fetch(path, { ...options, headers });
}

async function api(path, options = {}) {
  const started = performance.now();
  let response = await send(path, options, savedKey());
  if (response.status === 401) {
    const key = window.prompt("This server asks for an API key:");
    saveKey(key);
    if (key) response = await send(path, options, key);
    if (response.status === 401) saveKey(null); // wrong: ask again next time
  }
  let body = null;
  try {
    body = await response.json();
  } catch {
    // an empty or non-JSON body: handled below through the status
  }
  if (!response.ok) {
    const detail = body && body.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`,
    );
  }
  return {
    data: body,
    stages: parseServerTiming(response.headers.get("Server-Timing")),
    ms: performance.now() - started,
  };
}

const repoId = () => $("repo").value;
const query = (params) => new URLSearchParams(params).toString();

// --- pieces of the page -----------------------------------------------------------

function duration(ms) {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

function timingsLine({ stages, ms }) {
  return el(
    "div",
    { class: "timings" },
    el("span", {}, "Took ", el("b", { text: duration(ms) })),
    stages.map((stage) => el("span", { text: `${stage.name.replaceAll("_", " ")} ${duration(stage.ms)}` })),
  );
}

function codeBlock(text, firstLine, highlight) {
  const lines = text.split("\n");
  return el(
    "pre",
    { class: "code" },
    lines.map((line, index) => {
      const number = firstLine + index;
      const hit = highlight && number >= highlight[0] && number <= highlight[1];
      return el(
        "span",
        { class: hit ? "line hit" : "line" },
        el("span", { class: "no", text: firstLine > 0 ? String(number) : "" }),
        line || " ",
      );
    }),
  );
}

function prose(text) {
  return el("pre", { class: "code prose", text });
}

function chunkBlock(text, start, end) {
  // Line numbers only where they are true: a function is stored as it is in the
  // file, but the outline of a class leaves the method bodies out, and a symbol
  // match is a signature. Those are shown unnumbered; the location opens the file.
  const verbatim = text.split("\n").length === end - start + 1;
  return codeBlock(text, verbatim ? start : 0);
}

function locationButton(path, start, end) {
  const label = start === end ? `${path}:${start}` : `${path}:${start}-${end}`;
  return el("button", {
    class: "location",
    type: "button",
    text: label,
    title: "Show these lines in the file",
    onclick: () => openViewer(path, start, end),
  });
}

function isHistory(source) {
  return source.start_line === 0;
}

function reference(source) {
  // History has a reference and a link instead of a file and lines.
  const names = { commit: "commit", pull: "pull request #", issue: "issue #" };
  const [kind, id] = source.path.split(":");
  const label = kind === "commit" ? `commit ${id.slice(0, 12)}` : `${names[kind] || ""}${id}`;
  return source.url
    ? el("a", { class: "location", href: source.url, target: "_blank", rel: "noreferrer", text: label })
    : el("span", { class: "location", text: label });
}

function sourceCard(source) {
  return el(
    "article",
    { class: "card", id: `source-${source.number}` },
    el(
      "div",
      { class: "card-head" },
      el("span", { class: "cite", text: `[${source.number}]` }),
      el("span", { class: "badge", text: source.kind }),
      el("span", { class: "title", text: source.title }),
      isHistory(source) ? reference(source) : locationButton(source.path, source.start_line, source.end_line),
    ),
    isHistory(source)
      ? prose(source.content)
      : chunkBlock(source.content, source.start_line, source.end_line),
  );
}

function answerText(text) {
  // "[2]" in the answer becomes a button that jumps to source 2.
  const parts = text.split(/(\[\d+\])/g);
  return el(
    "div",
    { class: "answer" },
    parts.map((part) => {
      const match = /^\[(\d+)\]$/.exec(part);
      if (!match) return part;
      return el("button", {
        class: "cite",
        type: "button",
        text: part,
        title: `Show source ${match[1]}`,
        onclick: () => {
          const card = $(`source-${match[1]}`);
          if (!card) return;
          const hidden = card.closest("details");
          if (hidden) hidden.open = true;
          card.scrollIntoView({ behavior: "smooth", block: "center" });
          card.classList.add("flash");
          setTimeout(() => card.classList.remove("flash"), 1600);
        },
      });
    }),
  );
}

// --- running a form -------------------------------------------------------------

function onSubmit(formId, outputId, work) {
  const form = $(formId);
  const output = $(outputId);
  const button = form.querySelector('button[type="submit"]');
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!repoId()) {
      output.replaceChildren(el("p", { class: "error", text: "No repository is indexed yet." }));
      return;
    }
    button.disabled = true;
    output.replaceChildren(
      el("p", {
        class: "notice",
        text: "Working… The first query after a start loads the models and can take a minute.",
      }),
    );
    try {
      output.replaceChildren(...(await work()).filter((node) => node));
    } catch (error) {
      output.replaceChildren(el("p", { class: "error", text: error.message }));
    } finally {
      button.disabled = false;
    }
  });
}

// --- ask ------------------------------------------------------------------------

// Under an answer about dependents: which of its words come from where.
const FROM_GRAPH =
  "Taken from the dependency graph. The language model added nothing usable to it.";
const GRAPH_THEN_MODEL =
  "The first paragraph comes from the dependency graph. Each line under it is one sentence the language model wrote about the code cited at its end.";

onSubmit("ask-form", "ask-output", async () => {
  const result = await api("/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo_id: Number(repoId()), question: $("ask-input").value }),
  });
  const answer = result.data;
  const cited = new Set(answer.citations.map((source) => source.number));
  const uncited = answer.sources.filter((source) => !cited.has(source.number));
  const nodes = [timingsLine(result), answerText(answer.answer)];
  if (!answer.by_model) {
    nodes.push(el("p", { class: "notice", text: FROM_GRAPH }));
  } else if (answer.abstained) {
    nodes.push(el("p", { class: "notice", text: "The model found no answer in the sources it was given." }));
  } else if (!answer.grounded) {
    nodes.push(el("p", { class: "error", text: "This answer cites no source, so it cannot be checked." }));
  }
  if (answer.rejected_citations.length) {
    nodes.push(
      el("p", {
        class: "notice",
        text: `Removed ${answer.rejected_citations.length} citation(s) that matched no retrieved source: ${answer.rejected_citations.join(", ")}`,
      }),
    );
  }
  if (answer.citations.length) {
    nodes.push(el("h2", { text: "Sources cited" }), ...answer.citations.map(sourceCard));
  }
  if (uncited.length) {
    nodes.push(
      el(
        "details",
        {},
        el("summary", { text: `Also shown to the model, not cited (${uncited.length})` }),
        el("div", { class: "output" }, uncited.map(sourceCard)),
      ),
    );
  }
  return nodes;
});

// --- search ---------------------------------------------------------------------

onSubmit("search-form", "search-output", async () => {
  const result = await api(
    `/search?${query({ repo_id: repoId(), q: $("search-input").value, mode: $("search-mode").value, limit: 10 })}`,
  );
  if (!result.data.length) return [timingsLine(result), el("p", { class: "notice", text: "No results." })];
  return [
    timingsLine(result),
    ...result.data.map((hit) =>
      el(
        "article",
        { class: "card" },
        el(
          "div",
          { class: "card-head" },
          el("span", { class: "badge", text: hit.kind }),
          el("span", { class: "title", text: hit.title }),
          locationButton(hit.path, hit.start_line, hit.end_line),
          el("span", { class: "score", text: `score ${hit.score.toFixed(3)}` }),
        ),
        chunkBlock(hit.snippet, hit.start_line, hit.end_line),
      ),
    ),
  ];
});

// --- impact ---------------------------------------------------------------------

const VERBS = {
  import: "imports",
  call: "calls",
  inherit: "inherits from",
  decorate: "is decorated with",
  use: "uses",
};

function shortName(qualifiedName) {
  const name = qualifiedName.split(".").slice(-2).join(".");
  return name.length > 34 ? `…${name.slice(-33)}` : name;
}

function dependencyGraph(impact) {
  const BOX = { width: 250, height: 24, gap: 8 };
  const COLUMN = BOX.width + 80;
  const MAX_ROWS = 14;
  const TOP = 30;

  const columns = [[{ name: impact.target.qualified_name, target: true }]];
  for (const dependent of impact.dependents) {
    (columns[dependent.distance] ||= []).push({
      name: dependent.symbol.qualified_name,
      via: dependent.via,
      confidence: dependent.confidence,
      test: dependent.symbol.is_test,
    });
  }

  const rows = Math.max(...columns.map((column) => Math.min(column.length, MAX_ROWS + 1)));
  const width = columns.length * COLUMN - 60;
  const height = TOP + rows * (BOX.height + BOX.gap) + 10;
  const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img" });
  root.append(svg("title", {}, `Dependents of ${impact.target.qualified_name}`));

  const position = new Map();
  // Where a column's "and N more" line is: dependents of something not drawn point there.
  const overflow = new Map();
  const boxes = [];
  columns.forEach((column, distance) => {
    const x = distance * COLUMN;
    const heading = svg("text", { x, y: 14, class: "column" });
    heading.textContent = distance === 0 ? "the symbol" : `distance ${distance} (${column.length})`;
    root.append(heading);
    column.slice(0, MAX_ROWS).forEach((node, row) => {
      const y = TOP + row * (BOX.height + BOX.gap);
      if (!position.has(node.name)) position.set(node.name, { x, y });
      boxes.push({ ...node, distance, x, y });
    });
    if (column.length > MAX_ROWS) {
      const y = TOP + MAX_ROWS * (BOX.height + BOX.gap);
      const more = svg("text", { x: x + 8, y: y + 16 });
      more.textContent = `and ${column.length - MAX_ROWS} more, listed below`;
      root.append(more);
      overflow.set(distance, { x, y });
    }
  });

  // Edges first, so the boxes are drawn over their ends.
  const symbolAt = position.get(impact.target.qualified_name);
  for (const box of boxes) {
    if (box.target) continue;
    // At distance 1 `via` is the symbol or something inside it (a method of the
    // class): both are drawn to the symbol.
    const to =
      box.distance === 1
        ? symbolAt
        : position.get(box.via) || overflow.get(box.distance - 1) || symbolAt;
    const fromY = box.y + BOX.height / 2;
    const toX = to.x + BOX.width;
    const toY = to.y + BOX.height / 2;
    const middle = (box.x + toX) / 2;
    root.append(
      svg("path", {
        class: box.confidence,
        d: `M ${box.x} ${fromY} C ${middle} ${fromY}, ${middle} ${toY}, ${toX} ${toY}`,
      }),
    );
  }
  for (const box of boxes) {
    const group = svg("g", {});
    const title = svg("title", {});
    title.textContent = box.name;
    const rect = svg("rect", {
      x: box.x,
      y: box.y,
      width: BOX.width,
      height: BOX.height,
      rx: 5,
      class: box.target ? "target" : box.test ? "test" : "",
    });
    const label = svg("text", { x: box.x + 8, y: box.y + 16 });
    label.textContent = shortName(box.name);
    group.append(title, rect, label);
    root.append(group);
  }
  return el("div", { class: "graph" }, root);
}

// A widely used class has thousands of dependents (Django's Model: 8,546). The
// nearest come first, so the table starts with those and holds the rest back.
const ROWS_SHOWN = 300;

function dependentRow(d) {
  return el(
    "tr",
    {},
    el("td", { text: String(d.distance) }),
    el("td", { class: "name", text: d.symbol.qualified_name + (d.symbol.is_test ? "  (test)" : "") }),
    el("td", { text: `${VERBS[d.kind] || d.kind} ${shortName(d.via)}` }),
    el("td", { class: `confidence-${d.confidence}`, text: d.confidence }),
    el("td", {}, locationButton(d.path, d.line, d.line)),
  );
}

function dependentsTable(dependents) {
  const body = el("tbody", {}, dependents.slice(0, ROWS_SHOWN).map(dependentRow));
  const table = el(
    "table",
    {},
    el("thead", {}, el("tr", {}, ["Distance", "Depends on it", "How", "Confidence", "Where"].map((h) => el("th", { text: h })))),
    body,
  );
  if (dependents.length <= ROWS_SHOWN) return table;
  const more = el(
    "p",
    { class: "hint" },
    `The nearest ${ROWS_SHOWN} of ${dependents.length}. `,
    el("button", {
      class: "location",
      type: "button",
      text: "Show all",
      onclick: () => {
        body.append(...dependents.slice(ROWS_SHOWN).map(dependentRow));
        more.remove();
      },
    }),
  );
  return el("div", {}, table, more);
}

onSubmit("impact-form", "impact-output", async () => {
  const result = await api(
    `/impact?${query({
      repo_id: repoId(),
      symbol: $("impact-input").value,
      depth: $("impact-depth").value,
      explain: $("impact-explain").checked,
    })}`,
  );
  const impact = result.data;
  const target = impact.target;
  const nodes = [
    timingsLine(result),
    el(
      "article",
      { class: "card" },
      el(
        "div",
        { class: "card-head" },
        el("span", { class: "badge", text: target.kind }),
        el("span", { class: "title", text: target.qualified_name }),
        locationButton(target.path, target.start_line, target.end_line),
      ),
    ),
  ];
  if (impact.alternatives.length) {
    // A property and its setter are two symbols with one name: say it once.
    const names = [...new Set(impact.alternatives.map((other) => other.qualified_name))];
    nodes.push(el("p", { class: "notice", text: `Other symbols with this name: ${names.join(", ")}` }));
  }
  if (!impact.dependents.length) {
    nodes.push(el("p", { class: "notice", text: "Nothing in the repository depends on it." }));
  } else {
    nodes.push(
      dependencyGraph(impact),
      el(
        "div",
        { class: "legend" },
        el("span", { class: "confidence-exact", text: "— exact: same file" }),
        el("span", { class: "confidence-import", text: "— import: followed into another file" }),
        el("span", {
          class: "confidence-override",
          text: "— — override: what a subclass runs instead",
        }),
        el("span", { class: "confidence-name", text: "- - name: guessed from a method name" }),
        el("span", { text: "dashed box: test code" }),
      ),
      dependentsTable(impact.dependents),
    );
  }
  if (impact.changed_together.length) {
    nodes.push(
      el("h2", { text: `Often changed in the same commit as ${target.path} (from history)` }),
      el(
        "table",
        {},
        el(
          "tbody",
          {},
          impact.changed_together.map((item) =>
            el(
              "tr",
              {},
              el("td", { text: `${item.together} of ${item.commits} commits` }),
              el("td", { class: "name", text: item.path }),
            ),
          ),
        ),
      ),
    );
  }
  if (impact.explanation) {
    nodes.push(
      el("h2", { text: "What depends on it, in words" }),
      answerText(impact.explanation.answer),
      el("p", { class: "notice", text: impact.explanation.by_model ? GRAPH_THEN_MODEL : FROM_GRAPH }),
      ...impact.explanation.citations.map(sourceCard),
    );
  }
  return nodes;
});

// --- history --------------------------------------------------------------------

onSubmit("history-form", "history-output", async () => {
  const result = await api(`/history/search?${query({ repo_id: repoId(), q: $("history-input").value, limit: 8 })}`);
  if (!result.data.length) {
    return [
      timingsLine(result),
      el("p", { class: "notice", text: "No results. Has the history been read? Run: codesearch fetch-history" }),
    ];
  }
  return [
    timingsLine(result),
    ...result.data.map((hit) =>
      el(
        "article",
        { class: "card" },
        el(
          "div",
          { class: "card-head" },
          el("span", { class: "badge", text: hit.kind === "pull" ? "pull request" : hit.kind }),
          el("span", { class: "title", text: hit.title }),
          hit.url
            ? el("a", { class: "location", href: hit.url, target: "_blank", rel: "noreferrer", text: hit.reference })
            : el("span", { class: "location", text: hit.reference }),
          el("span", { class: "score", text: `score ${hit.score.toFixed(3)}` }),
        ),
        prose(hit.snippet),
      ),
    ),
  ];
});

onSubmit("log-form", "history-output", async () => {
  const result = await api(`/history/symbol?${query({ repo_id: repoId(), symbol: $("log-input").value, limit: 30 })}`);
  const history = result.data;
  const nodes = [
    timingsLine(result),
    el(
      "article",
      { class: "card" },
      el(
        "div",
        { class: "card-head" },
        el("span", { class: "title", text: history.qualified_name }),
        locationButton(history.path, history.start_line, history.end_line),
      ),
    ),
  ];
  if (!history.commits.length) {
    nodes.push(el("p", { class: "notice", text: "No commits found for these lines." }));
    return nodes;
  }
  nodes.push(
    el(
      "table",
      {},
      el("thead", {}, el("tr", {}, ["Date", "Commit", "What it did", "Author"].map((h) => el("th", { text: h })))),
      el(
        "tbody",
        {},
        history.commits.map((commit) =>
          el(
            "tr",
            {},
            el("td", { text: commit.authored_at.slice(0, 10) }),
            el(
              "td",
              { class: "name" },
              commit.url
                ? el("a", { class: "location", href: commit.url, target: "_blank", rel: "noreferrer", text: commit.sha.slice(0, 12) })
                : commit.sha.slice(0, 12),
            ),
            el("td", { text: commit.subject }),
            el("td", { text: commit.author }),
          ),
        ),
      ),
    ),
  );
  return nodes;
});

// --- file viewer ----------------------------------------------------------------

const CONTEXT_LINES = 20;

async function openViewer(path, start, end) {
  const dialog = $("viewer");
  const body = $("viewer-body");
  $("viewer-title").textContent = start === end ? `${path}:${start}` : `${path}:${start}-${end}`;
  body.replaceChildren(el("p", { class: "notice", text: "Loading…" }));
  dialog.showModal();
  try {
    const { data } = await api(`/repos/${repoId()}/file?${query({ path })}`);
    const show = (whole) => {
      const first = whole ? 1 : Math.max(1, start - CONTEXT_LINES);
      const last = whole ? data.lines.length : Math.min(data.lines.length, end + CONTEXT_LINES);
      const block = codeBlock(data.lines.slice(first - 1, last).join("\n"), first, [start, end]);
      const nodes = [block];
      if (!whole && (first > 1 || last < data.lines.length)) {
        nodes.push(
          el("p", { class: "hint" }, el("button", { class: "location", type: "button", text: `Show the whole file (${data.lines.length} lines)`, onclick: () => show(true) })),
        );
      }
      body.replaceChildren(...nodes);
      const hit = block.querySelector(".hit");
      if (hit) hit.scrollIntoView({ block: "center" });
    };
    show(false);
  } catch (error) {
    body.replaceChildren(el("p", { class: "error", text: error.message }));
  }
}

$("viewer-close").addEventListener("click", () => $("viewer").close());

// --- tabs, repositories, status -------------------------------------------------

const tabs = [...document.querySelectorAll('[role="tab"]')];
for (const tab of tabs) {
  tab.addEventListener("click", () => {
    for (const other of tabs) {
      const selected = other === tab;
      other.setAttribute("aria-selected", String(selected));
      $(other.getAttribute("aria-controls")).hidden = !selected;
    }
  });
}

async function loadRepositories() {
  const select = $("repo");
  try {
    const { data } = await api("/repos");
    select.replaceChildren(...data.map((repo) => el("option", { value: repo.id, text: repo.name })));
    const describe = () => {
      const repo = data.find((candidate) => String(candidate.id) === select.value);
      $("repo-commit").textContent = repo && repo.indexed_commit ? `at commit ${repo.indexed_commit.slice(0, 12)}` : "";
    };
    select.addEventListener("change", describe);
    const preferred = data.find((repo) => repo.indexed_commit);
    if (preferred) select.value = String(preferred.id);
    describe();
    if (!data.length) $("repo-commit").textContent = "nothing indexed yet: run `codesearch index`";
  } catch (error) {
    $("repo-commit").textContent = error.message;
  }
}

async function loadStatus() {
  const status = $("status");
  try {
    // Answers 503 with the same body when a service is down, so read it either way.
    const { services } = await (await fetch("/health/ready")).json();
    const down = Object.keys(services).filter((name) => services[name] !== "ok");
    status.textContent = down.length ? `Down: ${down.join(", ")}` : "All services up";
    status.className = down.length ? "status bad" : "status ok";
  } catch {
    status.textContent = "The API does not answer";
    status.className = "status bad";
  }
}

loadRepositories();
loadStatus();
