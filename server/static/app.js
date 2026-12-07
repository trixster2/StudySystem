const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const MODULE_COLORS = ["#0F6E56", "#185FA5", "#BA7517", "#A32D2D", "#534AB7", "#993556"];
const TITLES = {
  overview: ["课程知识库", "总览"],
  search: ["检索", "检索课件原文"],
  graph: ["知识图谱", "知识图谱"],
  knowledge: ["知识点", "知识点"],
  documents: ["文档", "课件文档"],
  examples: ["例题", "例题"],
  exams: ["真题", "历年真题"],
  api: ["接口", "HTTP API"],
};

const state = {
  stats: null, tree: null, docs: [], examples: [],
  graph: null, graphFilter: "", graphView: { scale: 1, x: 0, y: 0 },
  graphNodes: [], graphEdges: [], hover: null, selected: null,
  reader: null, conceptId: null, exams: null, examPaper: "",
  courseId: "", courses: [], course: null, flashExam: "",
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (m) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[m]));
const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const fmt = (n) => Number(n ?? 0).toLocaleString("zh-CN");

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 2200);
}

async function api(path, opts) {
  let url = path;
  // 每个科目一个独立入口：所有 /api/ 请求自动带上当前课程
  if (state.courseId && url.startsWith("/api/") && !/[?&]course_id=/.test(url)) {
    url += (url.includes("?") ? "&" : "?") + "course_id=" + encodeURIComponent(state.courseId);
  }
  const res = await fetch(url, opts);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

/* ---------------- 路由 ---------------- */

function go(view, opts = {}) {
  if (!TITLES[view]) view = "overview";
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  const [eyebrow, title] = TITLES[view];
  $("#eyebrow").textContent = eyebrow;
  $("#page-title").textContent = title;
  if (location.hash !== `#${view}`) history.replaceState(null, "", `#${view}`);
  window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });

  if (view === "overview") loadOverview();
  if (view === "search") { $("#search-input").focus(); }
  if (view === "graph") loadGraph();
  if (view === "knowledge") loadTree(opts);
  if (view === "documents") loadDocs();
  if (view === "examples") loadExamples();
  if (view === "exams") loadExams();
}

/* ---------------- 总览 ---------------- */

async function loadOverview() {
  try {
    if (!state.stats) state.stats = await api("/api/stats");
    if (!state.tree) state.tree = await api("/api/tree");
    renderStats();
    renderModules();
  } catch (e) { toast(`加载失败：${e.message}`); }
}

function renderStats() {
  const s = state.stats;
  if (!s) return;
  const items = [
    [fmt((s.doc_types && s.doc_types.courseware) ?? s.documents), "章课件", ""],
    [fmt(s.pages), "页原文", ""],
    [fmt(s.concepts), "个知识点", "accent"],
    [fmt(s.examples), "道例题", ""],
    [fmt(s.exams ?? 0), "道真题", "accent"],
    [fmt(s.prerequisites), "条前置关系", ""],
  ];
  $("#overview-stats").innerHTML = items.map(([n, l, c]) => `
    <div class="stat ${c}"><div class="num">${n}</div><div class="label">${l}</div></div>`).join("");
  // hero 文案里的数字跟着接口走，避免硬编码过期
  const lede = { "lede-concepts": s.concepts, "lede-evidence": s.evidence, "lede-prereq": s.prerequisites, "lede-exams": s.exams ?? 0 };
  for (const [id, v] of Object.entries(lede)) {
    const el = document.getElementById(id);
    if (el) el.textContent = fmt(v);
  }
}

function renderModules() {
  const mods = state.tree?.modules || [];
  const cn = "〇一二三四五六七八九十";
  const title = $("#mod-title");
  if (title) {
    title.textContent = mods.length <= 10
      ? `${cn[mods.length]}大模块`
      : `${mods.length} 个模块`;
  }
  const grid = $("#module-grid");
  grid.innerHTML = mods.map((m, i) => {
    const chapters = m.children || [];
    const concepts = chapters.reduce((a, c) => a + (c.children?.length || 1), 0);
    const color = MODULE_COLORS[i % MODULE_COLORS.length];
    const chips = chapters.slice(0, 4).map((c) => `<span class="chip">${esc(c.name.replace(/^\d+\s*/, ""))}</span>`).join("");
    return `<button class="module-card" data-module="${m.id}">
      <span class="module-bar" style="background:${color}"></span>
      <div class="idx">MODULE ${String(i + 1).padStart(2, "0")}</div>
      <h3>${esc(m.name)}</h3>
      <div class="counts">${chapters.length} 章 · ${concepts} 个知识点</div>
      <div class="chips">${chips}</div>
    </button>`;
  }).join("");
  $$(".module-card", grid).forEach((b) => b.addEventListener("click", () => go("knowledge", { module: b.dataset.module })));
}

/* ---------------- 检索 ---------------- */

function bindSearch() {
  $("#search-form").addEventListener("submit", (e) => { e.preventDefault(); doSearch(); });
  $("#search-doc").addEventListener("change", doSearch);
  $("#search-type").addEventListener("change", doSearch);
  $("#quick-search").addEventListener("click", () => go("search"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      e.preventDefault(); go("search");
    }
    if (e.key === "Escape") closeReader();
  });
}

function highlight(text, q) {
  let html = esc(text);
  const terms = [...new Set(q.split(/[\s,，。;；、]+/).filter((t) => t.length >= 2))]
    .sort((a, b) => b.length - a.length);
  for (const t of terms) {
    html = html.replace(new RegExp(escRe(esc(t)), "gi"), (m) => `<mark>${m}</mark>`);
  }
  return html;
}

async function doSearch() {
  const q = $("#search-input").value.trim();
  if (!q) { $("#search-input").focus(); return; }
  const box = $("#search-results");
  box.innerHTML = `<div class="empty-state small"><p>检索中…</p></div>`;
  const params = new URLSearchParams({ q, top_k: "15" });
  const doc = $("#search-doc").value;
  const type = $("#search-type").value;
  if (doc) params.set("document_id", doc);
  if (type) params.set("doc_type", type);
  try {
    const r = await api(`/api/search?${params}`);
    const mode = r.mode === "fts5_trigram" ? "全文索引" : "短词匹配";
    $("#search-meta").textContent = `${r.count} 条 · ${mode}`;
    if (!r.results.length) {
      box.innerHTML = `<div class="empty-state"><div class="empty-mark">∅</div><h3>没有命中</h3><p>试试更短的关键词，或换一个章节。</p></div>`;
      return;
    }
    box.innerHTML = r.results.map((x) => `
      <article class="result" data-doc="${x.document_id}" data-page="${x.page_number}">
        <div class="result-main">
          <div class="result-top">
            <span class="result-title">${esc(x.title || x.filename)}</span>
            <span class="result-page">p.${x.page_number}</span>
            <span class="result-score">${Number(x.score).toFixed(2)}</span>
          </div>
          <p class="result-snippet">${highlight(x.snippet || x.content, q)}</p>
          <div class="result-foot"><span>${esc(x.doc_type || "courseware")}</span><span>·</span><span>${esc(x.filename)}</span></div>
        </div>
        ${x.image_url ? `<img class="result-thumb" src="${x.image_url}" loading="lazy" alt="p.${x.page_number} 原图">` : ""}
      </article>`).join("");
    $$(".result", box).forEach((el) =>
      el.addEventListener("click", () => openReader(el.dataset.doc, Number(el.dataset.page), "image")));
  } catch (e) {
    box.innerHTML = `<div class="empty-state"><p>检索失败：${esc(e.message)}</p></div>`;
  }
}

/* ---------------- 文档 ---------------- */

async function loadDocs() {
  try {
    if (!state.docs.length) {
      const r = await api("/api/documents");
      state.docs = r.documents.sort((a, b) =>
        a.title.localeCompare(b.title, "zh-CN", { numeric: true }));
      const sel = $("#search-doc");
      sel.innerHTML = `<option value="">全部章节</option>` + state.docs.map((d) =>
        `<option value="${d.id}">${esc(d.title)}</option>`).join("");
    }
    const grid = $("#doc-grid");
    grid.innerHTML = state.docs.map((d) => {
      const no = (d.title.match(/^(\d+)/) || [, ""])[1];
      return `<button class="doc-card" data-id="${d.id}">
        <div class="no">${no || "·"}</div>
        <h3>${esc(d.title.replace(/^\d+\s*/, ""))}</h3>
        <div class="meta-row"><span>${d.page_count} 页</span><span>·</span><span>${d.chunk_count} 块</span><span>·</span><span>${esc(d.file_type)}</span></div>
      </button>`;
    }).join("");
    $("#doc-meta").textContent = `${state.docs.length} 份 · ${fmt(state.docs.reduce((a, d) => a + d.page_count, 0))} 页`;
    $$(".doc-card", grid).forEach((b) => b.addEventListener("click", () => openReader(b.dataset.id, 1)));
  } catch (e) { toast(`文档加载失败：${e.message}`); }
}

/* ---------------- 阅读器 ---------------- */

async function openReader(docId, page, mode = "image") {
  const doc = state.docs.find((d) => d.id === docId);
  if (!doc) return;
  state.reader = { doc, page, total: doc.page_count, mode };
  $("#drawer").classList.add("open");
  $("#drawer-backdrop").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
  await renderPage();
}

function setReaderMode(mode) {
  if (!state.reader) return;
  state.reader.mode = mode;
  $$("#reader-mode button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  renderPage();
}

async function renderPage() {
  const r = state.reader;
  if (!r) return;
  $("#drawer-eyebrow").textContent = "课件原文";
  $("#drawer-title").textContent = r.doc.title;
  $("#page-indicator").textContent = `${r.page} / ${r.total}`;
  $("#page-prev").disabled = r.page <= 1;
  $("#page-next").disabled = r.page >= r.total;
  $$("#reader-mode button").forEach((b) => b.classList.toggle("active", b.dataset.mode === r.mode));

  const body = $("#drawer-body");
  const label = `<p class="page-label">PAGE ${String(r.page).padStart(2, "0")}</p>`;
  if (r.mode === "image") {
    const src = `/api/documents/${r.doc.id}/page-image?page=${r.page}&width=1400`;
    body.innerHTML = `${label}<div class="page-image-wrap loading"><img class="page-image" src="${src}" alt="${esc(r.doc.title)} 第 ${r.page} 页原图"></div>`;
    const img = $(".page-image", body);
    img.addEventListener("load", () => img.parentElement.classList.remove("loading"));
    img.addEventListener("error", () => {
      body.innerHTML = `${label}<div class="empty-state small"><h3>这一页没有原图</h3><p>可能是格式暂不支持预览，可以先看抽取的文字。</p><button class="btn ghost small" id="to-text">查看文字</button></div>`;
      $("#to-text", body).addEventListener("click", () => setReaderMode("text"));
    });
    img.addEventListener("click", () => openLightbox(src, `${r.doc.title} · p.${r.page}`));
    return;
  }

  body.innerHTML = `${label}<p class="page-text">加载中…</p>`;
  try {
    const data = await api(`/api/documents/${r.doc.id}/pages?offset=${r.page - 1}&limit=1`);
    const text = data.chunks?.[0]?.content || "（本页没有可抽取的文字，可能是图或公式页。）";
    body.innerHTML = `${label}<p class="page-text">${esc(text)}</p>`;
  } catch (e) {
    body.innerHTML = `${label}<p class="page-text">加载失败：${esc(e.message)}</p>`;
  }
}

function closeReader() {
  $("#drawer").classList.remove("open");
  $("#drawer-backdrop").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  state.reader = null;
}

function openLightbox(src, caption) {
  $("#lightbox-img").src = src;
  $("#lightbox-open").href = src;
  $("#lightbox-caption").textContent = caption;
  $("#lightbox").classList.add("open");
  $("#lightbox").setAttribute("aria-hidden", "false");
}

function closeLightbox() {
  $("#lightbox").classList.remove("open");
  $("#lightbox").setAttribute("aria-hidden", "true");
  $("#lightbox-img").removeAttribute("src");
}

function bindDrawer() {
  $("#drawer-close").addEventListener("click", closeReader);
  $("#drawer-backdrop").addEventListener("click", closeReader);
  $("#lightbox-close").addEventListener("click", closeLightbox);
  $("#lightbox").addEventListener("click", (e) => { if (e.target.id === "lightbox") closeLightbox(); });
  $$("#reader-mode button").forEach((b) =>
    b.addEventListener("click", () => setReaderMode(b.dataset.mode)));
  $("#page-prev").addEventListener("click", () => { if (state.reader && state.reader.page > 1) { state.reader.page--; renderPage(); } });
  $("#page-next").addEventListener("click", () => { if (state.reader && state.reader.page < state.reader.total) { state.reader.page++; renderPage(); } });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && $("#lightbox").classList.contains("open")) { closeLightbox(); return; }
    if (!state.reader) return;
    if (e.key === "ArrowLeft" && state.reader.page > 1) { state.reader.page--; renderPage(); }
    if (e.key === "ArrowRight" && state.reader.page < state.reader.total) { state.reader.page++; renderPage(); }
  });
}

/* ---------------- 知识点树 ---------------- */

async function loadTree(opts = {}) {
  try {
    if (!state.tree) state.tree = await api("/api/tree");
    renderTree();
    if (opts.concept) {
      // 从例题/图谱跳进来时，展开所在章节并定位
      const btn = $(`.concept-row[data-id="${opts.concept}"]`);
      if (btn) {
        const cd = btn.closest("details");
        if (cd) cd.open = true;
        const md = btn.closest('details[data-module]');
        if (md) md.open = true;
        btn.scrollIntoView({ block: "center" });
      }
      loadConcept(opts.concept);
    }
    if (opts.module) {
      const el = $(`#tree details[data-module="${opts.module}"]`);
      if (el) { el.open = true; el.scrollIntoView({ block: "center" }); }
    }
  } catch (e) { toast(`知识点加载失败：${e.message}`); }
}

function renderTree() {
  const q = $("#tree-filter").value.trim();
  const wrap = $("#tree");
  wrap.innerHTML = "";
  (state.tree?.modules || []).forEach((m) => {
    const chapters = m.children || [];
    const details = document.createElement("details");
    details.dataset.module = m.id;
    details.open = true;
    // 三级结构：模块 → 章节 → 叶子；两级结构（如大学物理）：模块 → 叶子
    const count = chapters.reduce((a, c) => a + (c.children?.length || 1), 0);
    details.innerHTML = `<summary class="module-row"><span class="caret">▶</span><span>${esc(m.name)}</span><span class="meta" style="margin-left:auto">${count}</span></summary>`;
    let visible = 0;
    chapters.forEach((ch, idx) => {
      const kids = ch.children || [];
      if (!kids.length) {
        if (q && !ch.name.includes(q)) return;
        visible += 1;
        const b = document.createElement("button");
        b.className = "concept-row";
        b.dataset.id = ch.id;
        b.textContent = ch.name;
        details.appendChild(b);
        return;
      }
      const matched = kids.filter((c) => !q || c.name.includes(q));
      if (!matched.length) return;
      visible += matched.length;
      const cd = document.createElement("details");
      cd.open = !!q || idx === 0;
      cd.innerHTML = `<summary class="chapter-row"><span class="caret">▶</span><span>${esc(ch.name)}</span></summary>`;
      matched.forEach((c) => {
        const b = document.createElement("button");
        b.className = "concept-row";
        b.dataset.id = c.id;
        b.textContent = c.name;
        cd.appendChild(b);
      });
      details.appendChild(cd);
    });
    if (q && !visible) return;
    wrap.appendChild(details);
  });
}

async function loadConcept(id) {
  state.conceptId = id;
  $$(".concept-row").forEach((b) => b.classList.toggle("active", b.dataset.id === id));
  const pane = $("#concept-detail");
  pane.innerHTML = `<div class="empty-state small"><p>加载中…</p></div>`;
  try {
    const c = await api(`/api/concepts/${id}`);
    pane.innerHTML = renderConceptDetail(c);
    $$("[data-open-concept]", pane).forEach((el) => el.addEventListener("click", () => loadConcept(el.dataset.openConcept)));
    $$("[data-open-doc]", pane).forEach((el) => el.addEventListener("click", () => openReader(el.dataset.openDoc, Number(el.dataset.page), "image")));
    $$("[data-exam]", pane).forEach((el) => el.addEventListener("click", () => {
      // 跳到真题页并定位到这道题：先清掉筛选，否则目标卡片可能不在列表里
      state.flashExam = el.dataset.exam;
      state.examPaper = "";
      const sel = $("#exam-concept"); if (sel) sel.value = "";
      const kw = $("#exam-q"); if (kw) kw.value = "";
      go("exams");
    }));
    $$("[data-lightbox]", pane).forEach((img) => img.addEventListener("click", (e) => {
      e.stopPropagation();
      openLightbox(img.dataset.lightbox, img.alt);
    }));
  } catch (e) {
    pane.innerHTML = `<div class="empty-state"><p>加载失败：${esc(e.message)}</p></div>`;
  }
}

function findModuleName(conceptId) {
  for (const m of state.tree?.modules || []) {
    for (const ch of m.children || []) {
      if (ch.id === conceptId || (ch.children || []).some((c) => c.id === conceptId)) return m.name;
    }
  }
  return "";
}

function difficultyDots(n) {
  return `<span class="difficulty">${[1, 2, 3, 4, 5].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>`;
}

function renderConceptDetail(c) {
  const mod = findModuleName(c.id);
  const chapter = c.parent?.name || "";
  const crumb = [mod, chapter].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join(" <span style='color:#C9C5B9'>/</span> ");
  const evidence = (c.evidence || []).map((e) => `
    <div class="evidence" data-open-doc="${e.document_id}" data-page="${e.page_number}">
      <div class="evidence-text">
        <p>“${esc(e.snippet)}”</p>
        <div class="src">${esc(e.title || e.filename)} · p.${e.page_number}<span class="src-link">查看原图</span></div>
      </div>
      ${e.image_url ? `<img class="evidence-thumb" src="${e.image_url}" loading="lazy" alt="p.${e.page_number} 原图">` : ""}
    </div>`).join("") || `<p class="exp-block">暂无原文证据。</p>`;
  const examples = (c.examples || []).map((x) => `
    <div class="example-mini">
      ${x.image_url ? `<img class="mini-thumb" src="${x.image_url}" loading="lazy" data-lightbox="${x.image_full_url || x.image_url}" alt="p.${x.page} 原图">` : ""}
      <div class="mini-body">
        <p class="stem">${esc(x.stem)}</p>
        <span class="ans">${esc(x.answer)}</span>
        ${x.explanation ? `<p class="exp-block" style="margin-top:8px">${esc(x.explanation)}</p>` : ""}
      </div>
    </div>`).join("") || `<p class="exp-block">暂无例题。</p>`;
  const chips = (arr) => arr.length ? `<div class="chip-row">${arr.map((x) => `<button class="chip-btn" data-open-concept="${x.id}">${esc(x.name)}</button>`).join("")}</div>` : `<p class="exp-block">无。</p>`;
  const exams = (c.exams || []).map((x) => `
    <div class="example-mini exam-mini">
      ${x.image_url ? `<img class="mini-thumb" src="${x.image_url}" loading="lazy" data-lightbox="${x.image_url}" alt="${esc(x.code)} 原题">` : ""}
      <div class="mini-body">
        <p class="stem"><span class="exam-code">${esc(x.code || "真题")}</span> ${esc(x.stem)}</p>
        <span class="ans">${esc(x.answer)}</span>
        ${x.explanation ? `<p class="exp-block" style="margin-top:8px">${esc(x.explanation)}</p>` : ""}
      </div>
    </div>`).join("") || `<p class="exp-block">暂无真题。</p>`;
  return `<div class="detail-wrap">
    <div class="crumb">${crumb}</div>
    <h1>${esc(c.name)}</h1>
    <div class="badges">
      ${difficultyDots(c.difficulty)}
      <span class="chip">${c.status === "approved" ? "已审核" : "草稿"}</span>
      <span class="chip">${c.source_type === "ai_extracted" ? "AI 蒸馏" : esc(c.source_type)}</span>
      <span class="chip">${(c.evidence || []).length} 条证据</span>
      ${(c.exams || []).length ? `<span class="chip">${c.exams.length} 道真题</span>` : ""}
    </div>
    <p class="def-block">${esc(c.definition)}</p>
    ${c.explanation ? `<h3 class="subhead">讲解</h3>${c.explanation.split("\n").filter((t) => t.trim()).map((t) => `<p class="exp-block">${esc(t)}</p>`).join("")}` : ""}
    <h3 class="subhead">原文证据</h3>
    <div class="evidence-list">${evidence}</div>
    <h3 class="subhead">例题</h3>
    <div class="example-list">${examples}</div>
    ${(c.exams || []).length ? `<h3 class="subhead">考过的真题</h3>
    <div class="example-list">${exams}</div>` : ""}
    ${(c.related_exams || []).length ? `<h3 class="subhead">用到它的真题</h3>
    <div class="chip-row">${(c.related_exams).map((x) => `<button class="sim-chip rel-exam" data-exam="${x.id}" title="${esc(x.stem)}">${esc(paperShort(x.paper))} ${esc(x.code)}</button>`).join("")}</div>
    <p class="exp-block">这些真题考的是依赖本数学工具的电路考点，点开可定位到原题。</p>` : ""}
    <h3 class="subhead">前置知识</h3>
    ${chips(c.prerequisites || [])}
    <h3 class="subhead">后继知识</h3>
    ${chips(c.dependents || [])}
    ${(c.children || []).length ? `<h3 class="subhead">包含</h3>${chips(c.children)}` : ""}
  </div>`;
}

/* ---------------- 例题 ---------------- */

async function loadExamples() {
  try {
    if (!state.examples.length) {
      const r = await api("/api/examples");
      state.examples = r.examples;
    }
    const sel = $("#example-concept");
    if (sel.options.length <= 1) {
      const concepts = new Map();
      state.examples.forEach((x) => { if (x.concept) concepts.set(x.concept.id, x.concept.name); });
      const opts = [...concepts].sort((a, b) => a[1].localeCompare(b[1], "zh-CN"));
      sel.innerHTML = `<option value="">全部知识点</option>` + opts.map(([id, name]) =>
        `<option value="${id}">${esc(name)}</option>`).join("");
    }
    renderExamples();
  } catch (e) { toast(`例题加载失败：${e.message}`); }
}

function renderExamples() {
  const filter = $("#example-concept").value;
  const list = filter ? state.examples.filter((x) => x.concept?.id === filter) : state.examples;
  const grid = $("#example-grid");
  grid.innerHTML = list.map((x) => {
    const media = x.image_url
      ? `<button class="ex-media" data-doc="${x.document_id}" data-page="${x.page}" data-full="${x.image_full_url}" title="点击查看原图">
           <img src="${x.image_url}" loading="lazy" alt="${esc(x.chapter || "课件")} 第 ${x.page} 页">
           <span class="ex-page">p.${x.page}</span>
           <span class="ex-zoom">查看原图</span>
         </button>`
      : `<div class="ex-media empty"><span>暂无原图</span></div>`;
    return `<article class="example-card">
      ${media}
      <div class="ex-body">
        <div class="top">
          ${x.concept
            ? `<button class="concept-chip" data-concept="${x.concept.id}" title="打开知识点">${esc(x.concept.name)}</button>`
            : `<span class="concept-chip missing">未绑定知识点</span>`}
          <span class="ex-source" title="${esc(x.chapter || "课件")}">${esc(x.chapter || "课件")}</span>
        </div>
        <p class="stem">${esc(x.stem)}</p>
        <div class="answer">
          <div class="ans-line">${esc(x.answer)}</div>
          ${x.explanation ? `<p class="exp">${esc(x.explanation)}</p>` : ""}
        </div>
        <div class="actions">
          <button class="btn ghost small reveal">显示答案</button>
          <button class="btn ghost small origin">对照原文</button>
        </div>
      </div>
    </article>`;
  }).join("") || `<div class="empty-state"><h3>没有例题</h3><p>换一个知识点试试。</p></div>`;
  $("#example-meta").textContent = `${state.examples.length} 道 · 全部绑定知识点`;
  $("#example-filter-meta").textContent = filter ? `${list.length} 道` : "";
  bindExampleCards(grid);
}

function bindExampleCards(grid) {
  $$(".reveal", grid).forEach((b) => b.addEventListener("click", () => {
    const card = b.closest(".example-card");
    card.classList.toggle("revealed");
    b.textContent = card.classList.contains("revealed") ? "收起答案" : "显示答案";
  }));
  $$(".concept-chip[data-concept]", grid).forEach((b) =>
    b.addEventListener("click", () => go("knowledge", { concept: b.dataset.concept })));
  $$(".ex-media[data-doc]", grid).forEach((m) => m.addEventListener("click", () => {
    const img = m.querySelector("img");
    if (m.dataset.full) openLightbox(m.dataset.full, img?.alt || "");
  }));
  $$(".origin", grid).forEach((b) => b.addEventListener("click", () => {
    const m = $(".ex-media[data-doc]", b.closest(".example-card"));
    if (m) openReader(m.dataset.doc, Number(m.dataset.page), "image");
  }));
}

/* ---------------- 图谱 ---------------- */

let canvas, ctx, dpr = 1, gW = 0, gH = 0, raf = null;

async function loadGraph() {
  if (!state.graph) {
    try { state.graph = await api("/api/graph"); }
    catch (e) { toast(`图谱加载失败：${e.message}`); return; }
    const mods = (state.tree?.modules) || [];
    const sel = $("#graph-module");
    sel.innerHTML = `<option value="">全部模块</option>` + mods.map((m) =>
      `<option value="${m.id}">${esc(m.name)}</option>`).join("");
    const legend = $("#graph-legend");
    legend.innerHTML = mods.map((m, i) => `<span><i style="background:${MODULE_COLORS[i % 6]}"></i>${esc(m.name)}</span>`).join("");
  }
  buildGraph();
}

function buildGraph() {
  const all = state.graph.nodes;
  const filter = state.graphFilter;
  const keep = new Set(all.filter((n) => !filter || n.module_id === filter).map((n) => n.id));
  const nodes = all.filter((n) => keep.has(n.id)).map((n) => ({ ...n }));
  const edges = state.graph.edges.filter((e) => keep.has(e.source) && keep.has(e.target));
  layoutGraph(nodes, edges);
  state.graphNodes = nodes;
  state.graphEdges = edges;
  state.selected = null;
  $("#graph-panel").innerHTML = `<div class="empty-state small"><h3>选一个节点</h3><p>点击图中的知识点，查看定义、原文证据和例题。</p></div>`;
  resizeCanvas();
  fitGraph();
  drawGraph();
}

function layoutGraph(nodes, edges) {
  const W = 1000, H = 720;
  const mods = [...new Set(nodes.filter((n) => n.depth === 0).map((n) => n.id))];
  const centers = {};
  mods.forEach((id, i) => {
    const a = (2 * Math.PI * i) / Math.max(mods.length, 1) - Math.PI / 2;
    centers[id] = { x: W / 2 + Math.cos(a) * 320, y: H / 2 + Math.sin(a) * 260 };
  });
  let seed = 42;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; };
  const groups = {};
  nodes.forEach((n) => { (groups[n.module_id] ||= []).push(n); });
  Object.entries(groups).forEach(([mid, arr]) => {
    const c = centers[mid] || { x: W / 2, y: H / 2 };
    arr.forEach((n, i) => {
      const a = (2 * Math.PI * i) / arr.length;
      const r = 30 + Math.sqrt(i) * 15;
      n.x = c.x + Math.cos(a) * r + (rnd() - .5) * 10;
      n.y = c.y + Math.sin(a) * r + (rnd() - .5) * 10;
    });
  });
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  for (let it = 0; it < 300; it++) {
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j];
        let dx = b.x - a.x, dy = b.y - a.y;
        let d2 = dx * dx + dy * dy;
        if (d2 > 40000 || d2 < .01) continue;
        const d = Math.sqrt(d2);
        const f = 700 / d2;
        const fx = (dx / d) * f, fy = (dy / d) * f;
        a.x -= fx; a.y -= fy; b.x += fx; b.y += fy;
      }
    }
    edges.forEach((e) => {
      const a = byId[e.source], b = byId[e.target];
      if (!a || !b) return;
      let dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || .01;
      const f = (d - 50) * .014;
      const fx = (dx / d) * f, fy = (dy / d) * f;
      a.x += fx; a.y += fy; b.x -= fx; b.y -= fy;
    });
    nodes.forEach((n) => {
      const c = centers[n.module_id] || { x: W / 2, y: H / 2 };
      n.x += (c.x - n.x) * .004;
      n.y += (c.y - n.y) * .004;
    });
  }
}

function resizeCanvas() {
  canvas = $("#graph-canvas");
  ctx = canvas.getContext("2d");
  const wrap = canvas.parentElement;
  dpr = window.devicePixelRatio || 1;
  gW = wrap.clientWidth; gH = wrap.clientHeight;
  canvas.width = gW * dpr; canvas.height = gH * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function fitGraph() {
  const ns = state.graphNodes;
  if (!ns.length) return;
  const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const scale = Math.min((gW - 100) / (maxX - minX || 1), (gH - 100) / (maxY - minY || 1), 1.8);
  state.graphView.scale = Math.max(.2, scale);
  state.graphView.x = gW / 2 - ((minX + maxX) / 2) * state.graphView.scale;
  state.graphView.y = gH / 2 - ((minY + maxY) / 2) * state.graphView.scale;
}

function radiusOf(n) {
  if (n.depth === 0) return 13;
  if (n.depth === 1) return 8;
  return 4.2 + Math.min(n.degree || 0, 7) * .75;
}

function drawGraph() {
  if (!ctx) return;
  const v = state.graphView;
  ctx.clearRect(0, 0, gW, gH);
  ctx.fillStyle = "#FCFBF7"; ctx.fillRect(0, 0, gW, gH);
  ctx.save();
  ctx.translate(v.x, v.y);
  ctx.scale(v.scale, v.scale);

  const sel = state.selected;
  state.graphEdges.forEach((e) => {
    const a = state.graphNodes.find((n) => n.id === e.source);
    const b = state.graphNodes.find((n) => n.id === e.target);
    if (!a || !b) return;
    const hot = sel && (e.source === sel || e.target === sel);
    const hierarchy = e.relation_type === "parent_of";
    ctx.beginPath();
    ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
    ctx.strokeStyle = hot ? "#0F6E56" : hierarchy ? "rgba(108,115,110,.10)" : "rgba(108,115,110,.24)";
    ctx.lineWidth = hot ? 1.4 / v.scale : (hierarchy ? .45 : .75) / v.scale;
    ctx.stroke();
  });

  state.graphNodes.forEach((n) => {
    const r = radiusOf(n);
    const color = MODULE_COLORS[n._color ?? 0] || "#0F6E56";
    if (n.id === sel) {
      ctx.beginPath(); ctx.arc(n.x, n.y, r + 5, 0, 2 * Math.PI);
      ctx.fillStyle = "rgba(15,110,86,.16)"; ctx.fill();
    }
    ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
    ctx.fillStyle = color; ctx.fill();
    ctx.lineWidth = 1.4 / v.scale; ctx.strokeStyle = "#FCFBF7"; ctx.stroke();
  });

  ctx.textAlign = "center"; ctx.textBaseline = "top";
  state.graphNodes.forEach((n) => {
    const isModule = n.depth === 0;
    const show = isModule || n.id === sel || n.id === state.hover
      || (n.depth === 1 && v.scale > 1.15)
      || (n.depth === 2 && (n.degree >= 6 || v.scale > 1.9));
    if (!show) return;
    const r = radiusOf(n);
    const size = isModule ? 13 : 11;
    ctx.font = `${isModule ? "600 " : ""}${size / v.scale}px "PingFang SC","Microsoft YaHei",sans-serif`;
    const y = n.y + r + 3 / v.scale;
    if (isModule) {
      const w = ctx.measureText(n.label).width;
      const padX = 7 / v.scale, h = 17 / v.scale;
      ctx.fillStyle = "rgba(252,251,247,.94)";
      ctx.strokeStyle = "rgba(210,206,194,.9)";
      ctx.lineWidth = .6 / v.scale;
      ctx.beginPath();
      ctx.roundRect(n.x - w / 2 - padX, y - 1 / v.scale, w + padX * 2, h, 4 / v.scale);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#1B211E";
    } else {
      ctx.fillStyle = "rgba(60,68,64,.82)";
    }
    ctx.fillText(n.label, n.x, y);
  });
  ctx.restore();
}

function bindGraph() {
  canvas = $("#graph-canvas");
  $("#graph-module").addEventListener("change", (e) => { state.graphFilter = e.target.value; buildGraph(); });
  $("#graph-reset").addEventListener("click", () => { buildGraph(); });

  let drag = null;
  const local = (e) => {
    const r = canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  canvas.addEventListener("mousedown", (e) => {
    const p = local(e);
    const n = pickNode(p.x, p.y);
    if (n) {
      drag = { mode: "node", node: n, sx: e.clientX, sy: e.clientY,
               ox: n.x, oy: n.y, moved: false };
    } else {
      drag = { mode: "pan", x: e.clientX, y: e.clientY,
               ox: state.graphView.x, oy: state.graphView.y, moved: false };
    }
    canvas.style.cursor = "grabbing";
  });

  window.addEventListener("mousemove", (e) => {
    if (drag) {
      const dx = e.clientX - (drag.mode === "node" ? drag.sx : drag.x);
      const dy = e.clientY - (drag.mode === "node" ? drag.sy : drag.y);
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.mode === "node") {
        // 拖动节点：坐标从屏幕换算回世界坐标，并钉住位置
        drag.node.x = drag.ox + dx / state.graphView.scale;
        drag.node.y = drag.oy + dy / state.graphView.scale;
        drag.node.pinned = true;
      } else {
        state.graphView.x = drag.ox + dx;
        state.graphView.y = drag.oy + dy;
      }
      drawGraph();
      return;
    }
    if (!canvas.matches(":hover")) return;
    const p = local(e);
    const n = pickNode(p.x, p.y);
    if ((n?.id || null) !== state.hover) {
      state.hover = n?.id || null;
      canvas.style.cursor = n ? "pointer" : "grab";
      drawGraph();
    }
  });

  window.addEventListener("mouseup", () => {
    if (!drag) return;
    const wasClick = !drag.moved;
    const node = drag.mode === "node" ? drag.node : null;
    drag = null;
    canvas.style.cursor = "grab";
    if (wasClick && node) selectGraphNode(node.id);
  });

  canvas.addEventListener("dblclick", (e) => {
    const p = local(e);
    const n = pickNode(p.x, p.y);
    if (n) go("knowledge", { concept: n.id });
  });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const v = state.graphView;
    const wx = (mx - v.x) / v.scale, wy = (my - v.y) / v.scale;
    const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    v.scale = Math.min(4, Math.max(.2, v.scale * factor));
    v.x = mx - wx * v.scale; v.y = my - wy * v.scale;
    drawGraph();
  }, { passive: false });
  window.addEventListener("resize", () => {
    if ($("#view-graph").classList.contains("active")) { resizeCanvas(); drawGraph(); }
  });
}

function pickNode(mx, my) {
  const v = state.graphView;
  const wx = (mx - v.x) / v.scale, wy = (my - v.y) / v.scale;
  let best = null, bestD = Infinity;
  for (const n of state.graphNodes) {
    const d = Math.hypot(n.x - wx, n.y - wy);
    if (d < radiusOf(n) + 6 / v.scale && d < bestD) { best = n; bestD = d; }
  }
  return best;
}

async function selectGraphNode(id) {
  state.selected = id;
  drawGraph();
  const panel = $("#graph-panel");
  panel.innerHTML = `<div class="empty-state small"><p>加载中…</p></div>`;
  try {
    const c = await api(`/api/concepts/${id}`);
    const ev = (c.evidence || []).slice(0, 2).map((e) =>
      `<div class="quote" data-open-doc="${e.document_id}" data-page="${e.page_number}">“${esc(e.snippet)}”<br><span style="font-size:10.5px;color:#9AA09B">p.${e.page_number} · 查看原图</span></div>`).join("");
    const ex = (c.examples || [])[0];
    panel.innerHTML = `
      <div class="crumb">${esc(findModuleName(id) || "")}</div>
      <h3>${esc(c.name)}</h3>
      <div class="badges">${difficultyDots(c.difficulty)}<span class="chip">${(c.evidence || []).length} 条证据</span></div>
      <p class="def">${esc(c.definition)}</p>
      <div class="mini-label">原文</div>${ev || `<p class="def">暂无证据</p>`}
      ${ex ? `<div class="mini-label">例题</div><p class="def">${esc(ex.stem)}</p><p class="quote">${esc(ex.answer)}</p>${ex.image_url ? `<img class="panel-thumb" src="${ex.image_url}" loading="lazy" data-lightbox="${ex.image_full_url || ex.image_url}" alt="p.${ex.page} 原图">` : ""}` : ""}
      <div class="mini-label">前置</div>
      <div class="link-row">${(c.prerequisites || []).map((x) => `<button class="chip-btn" data-open-concept="${x.id}">${esc(x.name)}</button>`).join("") || `<span class="meta">无</span>`}</div>
      <div style="margin-top:18px"><button class="btn ghost small" data-detail="${c.id}">在知识点页打开</button></div>`;
    $$("[data-open-concept]", panel).forEach((b) => b.addEventListener("click", () => selectGraphNode(b.dataset.openConcept)));
    $$("[data-open-doc]", panel).forEach((b) => b.addEventListener("click", () => openReader(b.dataset.openDoc, Number(b.dataset.page), "image")));
    $$("[data-lightbox]", panel).forEach((img) => img.addEventListener("click", () => openLightbox(img.dataset.lightbox, img.alt)));
    $$("[data-detail]", panel).forEach((b) => b.addEventListener("click", () => { go("knowledge", { concept: b.dataset.detail }); }));
  } catch (e) {
    panel.innerHTML = `<p class="def">加载失败：${esc(e.message)}</p>`;
  }
}

/* ---------------- 真题 ---------------- */

async function loadExams() {
  try {
    if (!state.exams) {
      const r = await api("/api/exams");
      state.exams = r;
      const cs = new Map();
      r.papers.forEach((p) => p.questions.forEach((q) =>
        q.concepts.forEach((c) => cs.set(c.id, c.name))));
      $("#exam-concept").innerHTML = `<option value="">全部知识点</option>` +
        [...cs].sort((a, b) => a[1].localeCompare(b[1], "zh-CN"))
          .map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join("");
      const lede = $("#exam-lede");
      if (lede) lede.textContent = `${r.papers.length} 套卷、${r.count} 道题，原题图片与参考答案逐题对齐`;
      $("#exam-tabs").innerHTML =
        `<button class="exam-tab active" data-paper="">全部 ${r.count}</button>` +
        r.papers.map((p) => `<button class="exam-tab" data-paper="${p.key}">${esc(p.title)}<b>${p.count}</b></button>`).join("");
      $$("#exam-tabs .exam-tab").forEach((b) => b.addEventListener("click", () => {
        $$("#exam-tabs .exam-tab").forEach((x) => x.classList.toggle("active", x === b));
        state.examPaper = b.dataset.paper;
        renderExams();
      }));
      $("#exam-concept").addEventListener("change", renderExams);
      $("#exam-q").addEventListener("input", renderExams);
    }
    renderExams();
  } catch (e) { toast(`真题加载失败：${e.message}`); }
}

function paperShort(title) {
  const m = String(title).match(/^(\d{4})-(\d{4})[^（]*（([\d.]+) 学分）/);
  if (m) return `${m[1].slice(2)}-${m[2].slice(2)}(${m[3]})`;
  const y = String(title).match(/^(\d{4})-(\d{4})/);
  return y ? `${y[1].slice(2)}-${y[2].slice(2)}` : String(title).slice(0, 10);
}

/**
 * 真题卡片左侧图片区。同一道题可能有多张图：原卷扫描图 + 讲解图（例题）。
 * 有多张时渲染一排小标签切换，单张时保持原样。
 */
function examFigure(q) {
  const imgs = [];
  if (q.image_url) imgs.push({ short: "原卷图", full: "原卷图", url: q.image_url });
  (q.extra_images || []).forEach((x, i) => {
    if (!x.url) return;
    imgs.push({
      short: x.short || `讲解图${i > 0 ? i + 1 : ""}`,
      full: x.label || "讲解图",
      url: x.url,
    });
  });
  if (!imgs.length) return `<div class="exam-figure exam-nofig"><span>暂无原卷图</span></div>`;

  const first = imgs[0];
  const tabs = imgs.length > 1
    ? `<div class="exam-figtabs">${imgs.map((x, i) => `<button class="figtab${i === 0 ? " on" : ""}" data-src="${x.url}" data-label="${esc(x.full)}" title="${esc(x.full)}">${esc(x.short)}</button>`).join("")}</div>`
    : "";
  return `<div class="exam-figwrap">${tabs}
    <button class="exam-figure" data-lightbox="${first.url}" data-figlabel="${esc(first.full)}" title="查看${esc(first.full)}大图">
      <img src="${first.url}" loading="lazy" alt="${esc(q.paper)} ${esc(q.code)} ${esc(first.full)}">
    </button>
  </div>`;
}

function renderExams() {
  const r = state.exams;
  if (!r) return;
  const paper = state.examPaper || "";
  const cf = $("#exam-concept").value;
  const kw = $("#exam-q").value.trim();
  let items = [];
  r.papers.forEach((p) => {
    if (paper && p.key !== paper) return;
    p.questions.forEach((q) => items.push({ ...q, paper: p.title }));
  });
  if (cf) items = items.filter((q) => q.concepts.some((c) => c.id === cf));
  if (kw) items = items.filter((q) => (q.stem + q.answer + q.code).includes(kw));

  $("#exam-meta").textContent = `${items.length} / ${r.count} 题`;
  const box = $("#exam-list");
  if (!items.length) {
    box.innerHTML = `<p class="empty-hint">没有符合条件的真题，换个知识点或关键词试试。</p>`;
    return;
  }
  box.innerHTML = items.map((q) => `
    <article class="exam-card" data-qid="${q.id}">
      ${examFigure(q)}
      <div class="exam-main">
        <div class="exam-head">
          <span class="exam-paper" title="${esc(q.paper)}">${esc(paperShort(q.paper))} 期末</span>
          <span class="exam-code">${esc(q.code)}</span>
        </div>
        <p class="exam-stem">${esc(q.stem)}</p>
        <div class="exam-chips">
          ${q.concepts.map((c) => `<button class="concept-chip" data-concept="${c.id}">${esc(c.name)}</button>`).join("")}
        </div>
        <div class="exam-actions">
          <button class="btn ghost small toggle-answer">看答案</button>
          <button class="btn ghost small toggle-steps">解题要点</button>
        </div>
        <div class="exam-answer">
          <div class="ans-box">${esc(q.answer)}</div>
          <ol class="step-list">${(q.explanation || "").split("\n").filter(Boolean).map((t) => `<li>${esc(t)}</li>`).join("")}</ol>
        </div>
        ${q.similar.length ? `<div class="exam-sim">
          <span class="mini-label" title="相似度 = 0.4×题干文本相似 + 0.6×考点集合重合；只反映「考点组合接近」，不代表同一道题">相似题</span>
          ${q.similar.map((x) => `<button class="sim-chip" data-sim="${x.id}" title="相似度 ${Number(x.score).toFixed(2)}｜${esc(x.stem)}">${esc(paperShort(x.paper))} ${esc(x.code)}</button>`).join("")}
        </div>` : ""}
      </div>
    </article>`).join("");

  $$(".exam-card", box).forEach((card) => {
    const qid = card.dataset.qid;
    $(".toggle-answer", card).addEventListener("click", (e) => {
      card.classList.toggle("show-answer");
      e.target.textContent = card.classList.contains("show-answer") ? "收起答案" : "看答案";
    });
    $(".toggle-steps", card).addEventListener("click", (e) => {
      if (!card.classList.contains("show-answer")) {
        card.classList.add("show-answer");
        $(".toggle-answer", card).textContent = "收起答案";
      }
      card.classList.toggle("show-steps");
      e.target.textContent = card.classList.contains("show-steps") ? "收起要点" : "解题要点";
    });
    $$(".concept-chip", card).forEach((b) => b.addEventListener("click", () => {
      go("knowledge", { concept: b.dataset.concept });
    }));
    $$(".sim-chip", card).forEach((b) => b.addEventListener("click", () => {
      const target = $(`.exam-card[data-qid="${b.dataset.sim}"]`);
      if (target) { target.scrollIntoView({ behavior: "smooth", block: "center" }); target.classList.add("flash"); setTimeout(() => target.classList.remove("flash"), 1600); }
      else toast("该相似题在当前筛选条件下未显示");
    }));
    // 原卷图 / 讲解图 切换
    $$(".figtab", card).forEach((b) => b.addEventListener("click", () => {
      $$(".figtab", card).forEach((x) => x.classList.toggle("on", x === b));
      const fig = $(".exam-figure", card);
      const img = $("img", fig);
      fig.dataset.lightbox = b.dataset.src;
      fig.dataset.figlabel = b.dataset.label;
      fig.title = `查看${b.dataset.label}大图`;
      img.src = b.dataset.src;
      img.alt = b.dataset.label;
    }));
  });
  $$("[data-lightbox]", box).forEach((b) => b.addEventListener("click", () => openLightbox(b.dataset.lightbox, b.dataset.figlabel || "原题")));

  // 从知识点页「用到它的真题」跳过来时，定位并高亮目标题
  if (state.flashExam) {
    const target = $(`.exam-card[data-qid="${state.flashExam}"]`);
    state.flashExam = "";
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      target.classList.add("flash");
      setTimeout(() => target.classList.remove("flash"), 1800);
    }
  }
}

/* ---------------- 启动 ---------------- */

function bindNav() {
  $$(".nav-item").forEach((b) => b.addEventListener("click", () => go(b.dataset.view)));
  $$("[data-go]").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
  $("#tree-filter").addEventListener("input", renderTree);
  $("#tree").addEventListener("click", (e) => {
    const b = e.target.closest(".concept-row");
    if (b) loadConcept(b.dataset.id);
  });
  window.addEventListener("hashchange", () => go(readHash()));
}

function readHash() {
  return (location.hash.slice(1) || "overview").replace(/^\/+/, "");
}

/* 每个科目一个独立入口：/c/<course_id>，也兼容 ?course=<id> */
function readCourseId() {
  const m = location.pathname.match(/^\/c\/([^/]+)\/?$/);
  if (m) return decodeURIComponent(m[1]);
  return new URLSearchParams(location.search).get("course") || "";
}

function applyCourse(course, stats) {
  if (!course) return;
  state.course = course;
  document.title = `${course.name}知识库 · StudySystem`;
  const mark = $("#brand-mark");
  if (mark) mark.textContent = course.name.slice(0, 1);
  const bn = $("#brand-name");
  if (bn) bn.textContent = `${course.name}知识库`;
  const meta = $("#course-meta");
  // 两级结构的科目（如大学物理）叶子数为 0，退化成「节点数 − 模块数」
  const leaves = stats?.concepts || Math.max(0, (stats?.concept_nodes ?? 0) - (stats?.modules ?? 0));
  // 没有章节层（两级结构）时改报模块数，避免出现「0 章」
  const layer = stats?.chapters ? `${stats.chapters} 章` : `${stats?.modules ?? 0} 个模块`;
  if (meta) meta.textContent = `${layer} · ${fmt(leaves)} 个知识点`;
  const eb = $("#hero-eyebrow");
  if (eb) eb.textContent = `${course.name} · ${stats?.chapters ?? 0} 章课件`;
  const hint = $("#tree-empty-hint");
  if (hint) hint.textContent =
    `在上方知识树里选一个知识点（共 ${fmt(stats?.concept_nodes ?? 0)} 个节点），右侧显示定义、讲解、证据与真题。`;
  const sel = $("#course-select");
  if (sel) {
    sel.innerHTML = state.courses
      .map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
    sel.value = course.id;
  }
}

function bindCourseSwitch() {
  const sel = $("#course-select");
  if (!sel) return;
  sel.addEventListener("change", () => {
    location.href = `/c/${encodeURIComponent(sel.value)}`;
  });
}

async function init() {
  bindNav();
  bindSearch();
  bindDrawer();
  bindGraph();
  bindCourseSwitch();
  state.courseId = readCourseId();
  try {
    const crs = await api("/api/courses");
    state.courses = crs.courses || [];
  } catch (_) { /* 课程列表失败不影响主流程 */ }
  $("#example-concept").addEventListener("change", renderExamples);
  // 页面图缺失时不要留破图标
  document.addEventListener("error", (e) => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement)) return;
    img.classList.add("img-broken");
    const media = img.closest(".ex-media");
    if (media) media.classList.add("empty");
  }, true);
  try {
    const [stats, docs, tree] = await Promise.all([
      api("/api/stats"), api("/api/documents"), api("/api/tree"),
    ]);
    state.stats = stats;
    if (!state.courseId) state.courseId = stats.course_id || "";
    applyCourse(state.courses.find((c) => c.id === state.courseId), stats);
    state.docs = docs.documents.sort((a, b) =>
      a.title.localeCompare(b.title, "zh-CN", { numeric: true }));
    state.tree = tree;
    state.graph = await api("/api/graph");
    const mods = tree.modules || [];
    $("#graph-module").innerHTML = `<option value="">全部模块</option>` + mods.map((m) =>
      `<option value="${m.id}">${esc(m.name)}</option>`).join("");
    $("#graph-legend").innerHTML = mods.map((m, i) => `<span><i style="background:${MODULE_COLORS[i % 6]}"></i>${esc(m.name)}</span>`).join("");
    // 给节点分配模块色
    const colorOf = {};
    mods.forEach((m, i) => { colorOf[m.id] = i % 6; });
    state.graph.nodes.forEach((n) => { n._color = colorOf[n.module_id] ?? 0; });
    const sel = $("#search-doc");
    sel.innerHTML = `<option value="">全部章节</option>` + state.docs.map((d) =>
      `<option value="${d.id}">${esc(d.title)}</option>`).join("");
    renderStats();
    renderModules();
    go(readHash());
  } catch (e) {
    toast(`初始化失败：${e.message}`);
  }
}

document.addEventListener("DOMContentLoaded", init);
