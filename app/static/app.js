const $ = (id) => document.getElementById(id);
const lines = (v) => v.split("\n").map((s) => s.trim()).filter(Boolean);
const num = (v) => (v === "" ? null : Number(v));
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
};

const STATUSES = {
  a_postuler: "À postuler",
  postule: "Postulé",
  entrevue: "Entrevue",
  offre_recue: "Offre reçue",
  refus: "Refus",
};

let savedKeys = new Set();
let hosted = false;
let hasClaude = false;

async function api(path, options = {}) {
  const init = { ...options };
  if (options.json !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(options.json);
  }
  const resp = await fetch(path, init);
  let body = null;
  try {
    body = await resp.json();
  } catch {
    /* réponse vide */
  }
  if (resp.status === 401 && hosted && !path.startsWith("/api/compte/")) showLogin();
  if (!resp.ok) throw new Error((body && body.detail) || resp.statusText);
  return body;
}

const offerKey = (o) => `${o.source}/${o.id}`;

/* ---------- Onglets ---------- */

function showTab(name) {
  for (const btn of document.querySelectorAll(".tabs button")) {
    btn.setAttribute("aria-selected", String(btn.dataset.tab === name));
  }
  for (const tab of document.querySelectorAll(".tab")) {
    tab.hidden = tab.id !== `tab-${name}`;
  }
  if (name === "saved") loadSaved();
  if (name === "settings") loadSettings();
}

for (const btn of document.querySelectorAll(".tabs button")) {
  btn.addEventListener("click", () => showTab(btn.dataset.tab));
}

/* ---------- Avertissement de configuration ---------- */

async function refreshWarning() {
  const { claude, adzuna } = await api("/api/status");
  hasClaude = claude;
  const warning = $("config-warning");
  warning.replaceChildren();
  warning.hidden = hosted || (claude && adzuna);
  if (!warning.hidden) {
    const link = el("a", { href: "#", textContent: "Paramètres" });
    link.addEventListener("click", (e) => {
      e.preventDefault();
      showTab("settings");
    });
    const extras = [
      !adzuna && "une clé Adzuna (gratuite) affiche les offres directement ici",
      !claude && "une clé Claude affine l'analyse du CV et rédige des lettres de présentation",
    ].filter(Boolean);
    warning.append(`L'application fonctionne sans clé. Pour aller plus loin : ${extras.join(" ; ")}. Voir `, link, ".");
  }
  return { claude, adzuna };
}

/* ---------- Profil et critères ---------- */

function fillCriteria(c) {
  const f = $("criteria-form");
  f.titles.value = (c.titles || []).join("\n");
  f.region.value = c.region || "";
  f.radius_km.value = c.radius_km ?? 50;
  f.skills.value = (c.skills || []).join("\n");
  f.min_years_experience.value = c.min_years_experience ?? "";
  f.min_salary.value = c.min_salary ?? "";
  for (const input of f.querySelectorAll("input[type=checkbox]")) {
    input.checked = (c[input.name] || []).includes(input.value);
  }
  $("criteria-section").hidden = false;
}

function readCriteria() {
  const f = $("criteria-form");
  const checked = (name) => [...f.querySelectorAll(`input[name=${name}]:checked`)].map((i) => i.value);
  return {
    titles: lines(f.titles.value),
    region: f.region.value || null,
    radius_km: num(f.radius_km.value) ?? 50,
    skills: lines(f.skills.value),
    min_years_experience: num(f.min_years_experience.value),
    min_salary: num(f.min_salary.value),
    schedules: checked("schedules"),
    work_modes: checked("work_modes"),
  };
}

function showProfile(profile) {
  const p = $("profile-summary");
  p.hidden = !profile;
  if (profile) {
    const parts = [profile.target_titles[0], profile.region, `${profile.years_experience} ans d'expérience`];
    p.textContent = `Profil mémorisé : ${parts.filter(Boolean).join(" · ")}. Déposez un nouveau CV pour le remplacer.`;
  }
}

async function loadProfile() {
  const { profile, criteria } = await api("/api/profile");
  showProfile(profile);
  if (criteria) fillCriteria(criteria);
}

$("cv-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("cv-status").textContent = "Analyse du CV en cours…";
  try {
    const { profile, criteria, methode, avertissement } = await api("/api/cv", { method: "POST", body: new FormData(e.target) });
    fillCriteria(criteria);
    showProfile(profile);
    const how = methode === "claude" ? "par Claude" : "sur votre ordinateur";
    $("cv-status").textContent = [avertissement, `Profil extrait ${how} et mémorisé. Vérifiez et ajustez vos critères.`].filter(Boolean).join(" ");
  } catch (err) {
    $("cv-status").textContent = `Erreur : ${err.message}`;
  }
});

$("start-without-cv").addEventListener("click", (e) => {
  e.preventDefault();
  $("criteria-section").hidden = false;
  $("criteria-form").titles.focus();
});

const safeUrl = (u) => (/^https?:\/\//i.test(u) ? u : "#");

/* ---------- Recherche ---------- */

function renderLinks(links) {
  const list = $("links");
  list.replaceChildren();
  for (const l of links) {
    list.append(el("li", {}, el("a", { href: safeUrl(l.url), target: "_blank", rel: "noopener noreferrer", textContent: `${l.title} sur ${l.site}` })));
  }
}

function renderResults({ offres: matches, liens, adzuna }) {
  const list = $("results");
  list.replaceChildren();
  const note = $("results-note");
  note.hidden = adzuna;
  note.textContent = "Ajoutez une clé Adzuna gratuite (onglet Paramètres) pour voir ici les offres classées selon votre profil.";
  if (adzuna && !matches.length) {
    list.append(el("p", { textContent: "Aucune offre ne correspond. Essayez d'élargir vos critères." }));
  }
  renderLinks(liens);
  for (const m of matches) {
    const keep = el("button", { type: "button", className: "secondary small" });
    const setKept = (kept) => {
      keep.textContent = kept ? "Gardée ✓" : "Garder";
      keep.disabled = kept;
    };
    setKept(savedKeys.has(offerKey(m.offer)));
    keep.addEventListener("click", async () => {
      await api("/api/favorites", { method: "POST", json: { offer: m.offer, score: m.score } });
      savedKeys.add(offerKey(m.offer));
      setKept(true);
      updateSavedCount();
    });
    list.append(
      el(
        "li",
        {},
        el("span", { className: "score", textContent: `${m.score} %` }),
        el("a", { href: safeUrl(m.offer.url), target: "_blank", rel: "noopener noreferrer", textContent: m.offer.title }),
        el("p", { textContent: [m.offer.company, m.offer.location].filter(Boolean).join(" · ") }),
        el("p", { className: "hint", textContent: m.reasons.join(" · ") }),
        m.missing_skills.length
          ? el("p", { className: "hint", textContent: `Compétences non mentionnées : ${m.missing_skills.join(", ")}` })
          : null,
        keep,
      ),
    );
  }
  $("results-section").hidden = false;
}

$("criteria-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("search-status").textContent = "Recherche en cours…";
  try {
    const result = await api("/api/search", { method: "POST", json: readCriteria() });
    $("search-status").textContent = "";
    renderResults(result);
  } catch (err) {
    $("search-status").textContent = `Erreur : ${err.message}`;
  }
});

/* ---------- Mes offres ---------- */

function updateSavedCount() {
  $("saved-count").textContent = savedKeys.size ? `(${savedKeys.size})` : "";
}

async function loadSaved() {
  const favorites = await api("/api/favorites");
  savedKeys = new Set(favorites.map((f) => offerKey(f.offer)));
  updateSavedCount();
  const list = $("saved");
  list.replaceChildren();
  if (!favorites.length) {
    list.append(el("p", { className: "hint", textContent: "Aucune offre gardée pour l'instant. Utilisez « Garder » dans les résultats." }));
  }
  for (const f of favorites) {
    const path = `/api/favorites/${encodeURIComponent(f.offer.source)}/${encodeURIComponent(f.offer.id)}`;
    const select = el("select", { ariaLabel: "Statut" });
    for (const [value, label] of Object.entries(STATUSES)) {
      select.append(el("option", { value, textContent: label, selected: value === f.status }));
    }
    select.addEventListener("change", () => api(path, { method: "PATCH", json: { status: select.value } }));
    const note = el("textarea", { rows: 2, value: f.note, placeholder: "Notes (contact, date d'entrevue…)" });
    note.addEventListener("change", () => api(path, { method: "PATCH", json: { note: note.value } }));
    const remove = el("button", { type: "button", className: "secondary small", textContent: "Retirer" });
    remove.addEventListener("click", async () => {
      await api(path, { method: "DELETE" });
      loadSaved();
    });
    const letter = el("textarea", { rows: 12, value: f.letter || "", className: "letter", hidden: !f.letter, ariaLabel: "Lettre de présentation" });
    letter.addEventListener("change", () => api(path, { method: "PATCH", json: { letter: letter.value } }));
    const copy = el("button", { type: "button", className: "secondary small", textContent: "Copier la lettre", hidden: !f.letter });
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(letter.value);
        copy.textContent = "Copiée ✓";
      } catch {
        letter.select();
      }
    });
    const write = el("button", {
      type: "button", className: "secondary small", hidden: !hasClaude,
      textContent: f.letter ? "Rédiger une nouvelle lettre" : "Rédiger une lettre de présentation",
    });
    write.addEventListener("click", async () => {
      if (letter.value && !confirm("Remplacer la lettre actuelle ?")) return;
      write.disabled = true;
      write.textContent = "Rédaction en cours…";
      try {
        const updated = await api(`${path}/lettre`, { method: "POST" });
        letter.value = updated.letter;
        letter.hidden = false;
        copy.hidden = false;
        write.textContent = "Rédiger une nouvelle lettre";
      } catch (err) {
        write.textContent = "Rédiger une lettre de présentation";
        $("saved-status").textContent = `Erreur : ${err.message}`;
      }
      write.disabled = false;
    });
    list.append(
      el(
        "li",
        { className: "saved-item" },
        f.score !== null ? el("span", { className: "score", textContent: `${f.score} %` }) : null,
        el("a", { href: safeUrl(f.offer.url), target: "_blank", rel: "noopener noreferrer", textContent: f.offer.title }),
        el("p", { textContent: [f.offer.company, f.offer.location].filter(Boolean).join(" · ") }),
        el("div", { className: "row" }, select, write, copy, remove),
        note,
        letter,
      ),
    );
  }
}

$("show-manual").addEventListener("click", () => {
  $("manual-form").hidden = !$("manual-form").hidden;
});

$("manual-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/favorites/manuel", {
      method: "POST",
      json: {
        title: f.title.value, company: f.company.value || null, location: f.location.value || null,
        url: f.url.value, description: f.description.value,
      },
    });
    f.reset();
    f.hidden = true;
    $("saved-status").textContent = "Offre ajoutée.";
    loadSaved();
  } catch (err) {
    $("saved-status").textContent = `Erreur : ${err.message}`;
  }
});

/* ---------- Paramètres ---------- */

async function loadSettings() {
  if (hosted) return;
  const status = await api("/api/settings");
  for (const badge of document.querySelectorAll(".badge")) {
    const ok = status[badge.dataset.key];
    badge.textContent = ok ? "enregistrée" : "manquante";
    badge.className = `badge ${ok ? "ok" : "missing"}`;
  }
}

$("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const update = {};
  for (const input of e.target.querySelectorAll("input")) {
    if (input.value.trim()) update[input.name] = input.value.trim();
  }
  try {
    await api("/api/settings", { method: "PUT", json: update });
    e.target.reset();
    $("settings-status").textContent = "Clés enregistrées.";
    await loadSettings();
    await refreshWarning();
  } catch (err) {
    $("settings-status").textContent = `Erreur : ${err.message}`;
  }
});

$("forget-profile").addEventListener("click", async () => {
  await api("/api/profile", { method: "DELETE" });
  showProfile(null);
  $("criteria-form").reset();
  $("criteria-section").hidden = true;
  $("settings-status").textContent = "Profil effacé.";
});

$("restore-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const body = new FormData();
  body.append("file", file);
  try {
    const { offres } = await api("/api/sauvegarde", { method: "POST", body });
    $("backup-status").textContent = `Sauvegarde restaurée : profil, critères et ${offres} offre(s).`;
    await Promise.all([loadProfile(), loadSaved()]);
  } catch (err) {
    $("backup-status").textContent = `Erreur : ${err.message}`;
  }
  e.target.value = "";
});

/* ---------- Compte (version en ligne) ---------- */

function showLogin() {
  $("app-area").hidden = true;
  $("login-area").hidden = false;
}

function toggleSignup(signup) {
  $("signup-section").hidden = !signup;
  $("login-section").hidden = signup;
}

$("show-signup").addEventListener("click", (e) => {
  e.preventDefault();
  toggleSignup(true);
});
$("show-login").addEventListener("click", (e) => {
  e.preventDefault();
  toggleSignup(false);
});

async function submitAccount(e, path, statusId) {
  e.preventDefault();
  const f = e.target;
  const body = { email: f.email.value, password: f.password.value };
  if (f.consent) {
    body.consent = f.consent.checked;
    body.invitation = f.invitation.value;
  }
  try {
    await api(path, { method: "POST", json: body });
    f.reset();
    $(statusId).textContent = "";
    await start();
  } catch (err) {
    $(statusId).textContent = err.message;
  }
}

$("login-form").addEventListener("submit", (e) => submitAccount(e, "/api/compte/connexion", "login-status"));
$("signup-form").addEventListener("submit", (e) => submitAccount(e, "/api/compte/inscription", "signup-status"));

$("logout").addEventListener("click", async () => {
  await api("/api/compte/deconnexion", { method: "POST" });
  location.reload();
});

$("delete-account").addEventListener("click", async () => {
  if (!confirm("Supprimer définitivement votre compte et toutes vos données ?")) return;
  await api("/api/compte", { method: "DELETE" });
  location.reload();
});

/* ---------- Démarrage ---------- */

async function start() {
  const status = await api("/api/status");
  hosted = status.en_ligne;
  if (hosted) {
    $("settings-tab-label").textContent = "Mon compte";
    $("keys-area").hidden = true;
    $("account-area").hidden = false;
    $("delete-area").hidden = false;
    $("saved-hint").textContent = "Les offres gardées et l'avancement de vos candidatures, liés à votre compte.";
    $("invitation-label").hidden = !status.code_invitation;
    $("signup-form").invitation.required = status.code_invitation;
    if (!status.connecte) {
      showLogin();
      return;
    }
    $("account-email").textContent = status.courriel;
  }
  $("login-area").hidden = true;
  $("app-area").hidden = false;
  await refreshWarning();
  await Promise.all([loadProfile(), loadSaved()]);

}

start();
