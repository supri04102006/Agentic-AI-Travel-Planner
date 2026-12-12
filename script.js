const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
const rs = n => "₹" + n.toLocaleString("en-IN");
let position = {}, trip, current, shown = [];

document.head.insertAdjacentHTML("beforeend", `<style>
.row{display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #e0eeeb}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
.tile,.wx{background:#e8f3f1;border-radius:10px;padding:14px}
.wx{margin:10px 0;border-left:5px solid #1f7a6d}.bad .wx{background:#fdecea;border-color:#c0392b}
.bar{height:10px;background:#d5e8e5;border-radius:9px;overflow:hidden;margin:8px 0}.bar i{display:block;height:100%;background:#1f7a6d}
select{padding:10px;border-radius:8px;margin-right:8px}</style>`);
$("demo")?.parentElement.remove();   // remove old demo checkbox

function show(id) {
  document.querySelectorAll(".screen").forEach(s => s.hidden = s.id !== id);
  document.querySelector("nav").hidden = id === "login";
}
document.querySelectorAll("[data-go]").forEach(b => b.onclick = () => show(b.dataset.go));
$("loginForm").onsubmit = e => {
  e.preventDefault(); show("home");
  navigator.geolocation?.getCurrentPosition(p => position = { lat: p.coords.latitude, lng: p.coords.longitude });
};
$("interests").innerHTML = ["Nature", "History", "Temples", "Shopping", "Food", "Adventure"]
  .map(i => `<label class="chip"><input type="checkbox" name="i" value="${i}"> ${i}</label>`).join("");
$("start").min = $("end").min = new Date().toLocaleDateString("en-CA");

async function api(url, extra = {}) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...trip, ...extra }) });
  const data = await r.json();
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check your inputs");
  return data;
}
function budgetPopup(m) {
  document.getElementById("budgetToast")?.remove();

  const toast = document.createElement("div");
  toast.id = "budgetToast";
  toast.setAttribute("role", "alert");

  toast.style.cssText = `
    position: fixed;
    top: 20px;
    right: 20px;
    background: #fff0ee;
    color: #c0392b;
    border-left: 4px solid #c0392b;
    padding: 14px 18px;
    border-radius: 10px;
    box-shadow: 0 4px 15px #0002;
    z-index: 9999;
    font-size: 14px;
    max-width: 300px;
  `;

  toast.innerHTML = `
    <b>⚠️ Budget Exceeded!</b><br>
    Please increase your budget.<br>
    Minimum budget: <b>${rs(m.minimum)}</b>
  `;

  document.body.appendChild(toast);

  setTimeout(() => toast.remove(), 3000);
}


$("tripForm").onsubmit = async e => {
  e.preventDefault();
  const interests = [...document.querySelectorAll("[name=i]:checked")].map(x => x.value);
  if (interests.length < 2 || interests.length > 3) return alert("Select 2 or 3 interests");
  trip = { destination: $("destination").value, start: $("start").value, end: $("end").value,
    members: +$("members").value, budget: +$("budget").value, interests, exclude: [], ...position };
  shown = [];
  try {
    const m = await api("/api/budget");
    m.ok ? generate() : budgetPopup(m);
  } catch (err) { alert(err.message); }
};
$("edit").onclick = () => $("popup").close();

const mapLink = (a, b) => "https://www.google.com/maps/dir/?api=1&travelmode=driving&" + new URLSearchParams({
  origin: a ? a.name : `${position.lat},${position.lng}`, ...(a && { origin_place_id: a.id }),
  destination: b.name, destination_place_id: b.id });

async function generate() {
  show("result");
  $("result").innerHTML = "<h2>Checking weather and planning your trip…</h2>";
  try {
    current = await api("/api/plan");
    shown.push(...current.days.flatMap(d => d.stops.map(s => s.id)));
    render();
  } catch (err) { $("result").innerHTML = `<p>${esc(err.message)}</p><button onclick="show('form')">Back</button>`; }
}

function render() {
  const total = current.days.reduce((s, d) => s + d.cost.total, 0);
  const left = trip.budget - total, used = Math.min(100, Math.round(total * 100 / trip.budget));
  $("result").innerHTML = `<h2>Your travel plan</h2>
  <p>${esc(current.city)}, ${trip.members} traveller(s)<br><small>Resolved destination: ${esc(current.resolved)}</small></p>
  <div class="day"><h3>Budget overview</h3><div class="tiles">
    <div class="tile">Estimated group cost<br><b>${rs(total)}</b></div>
    <div class="tile">Per person<br><b>${rs(Math.round(total / trip.members))}</b></div>
    <div class="tile">${left < 0 ? "Amount over budget" : "Remaining"}<br><b>${rs(Math.abs(left))}</b></div></div>
    <p>Estimated budget used: ${used}%</p><div class="bar"><i style="width:${used}%"></i></div>
    <small>These are planning estimates, not live prices or bookings.</small>
    <label>Budget (₹)<input id="newBudget" type="number" min="1" value="${trip.budget}"></label>
    <label>Members<input id="newMembers" type="number" min="1" value="${trip.members}"></label>
    <button onclick="revise()">Revise whole trip</button></div>
  <div class="day"><h3>Nearby hotel suggestions</h3>${current.hotels.map(h =>
    `<div class="row"><span><b>${esc(h.name)}</b><br><small>${esc(h.address)}</small></span><span>${h.rating ? "⭐ " + h.rating : ""}</span></div>`).join("")}</div>
  ${current.days.map(dayCard).join("")}
  <button onclick="regenerate()">Regenerate plan</button> <button onclick="show('form')">Plan another trip</button>`;
  localStorage.setItem("lastTrip", $("result").innerHTML);
}

function dayCard(d, i) {
  const legs = d.stops.map((x, j) => {
    if (x.km == null) return "";
    const from = d.stops[j - 1];
    return `<div class="leg"><b>${from ? esc(from.name) : "Your location"} → ${esc(x.name)}</b><br>${x.km} km, ${x.min} min
      <a target="_blank" href="${mapLink(from, x)}">Check in Google Maps</a></div>`;
  }).join("");
  const list = a => `<ol>${a.map(x => `<li><b>${esc(x.name)}</b><br><small>${esc(x.address)}</small></li>`).join("")}</ol>`;
  return `<div class="day ${d.bad ? "bad" : ""}"><small>Day ${i + 1}</small><h3>${d.date}</h3>
    <div class="wx"><b>${d.bad ? "⚠️ " : "☀️ "}${d.headline}</b><br>${d.text}<br><small>${d.source}</small></div>
    <h4>${d.bad ? "Alternative indoor places (bad weather)" : "Planned attractions"}</h4>${list(d.stops)}
    <h4>Travel route</h4>${legs || "<p>Not available</p>"}
    ${d.alternatives.length ? `<h4>${d.bad ? "More indoor options" : "Backup places if weather changes"}</h4>${list(d.alternatives)}` : ""}
    <h4>Daily expenses (${d.cost.type} plan)</h4>
    ${Object.entries(d.cost.split).map(([k, v]) => `<div class="row"><span>${k}</span><span>${rs(v)}</span></div>`).join("")}
    <div class="row"><b>Daily total</b><b>${rs(d.cost.total)}</b></div><br>
    <select id="lvl${i}"><option>Comfort</option><option ${d.cost.type === "Saver" ? "selected" : ""}>Saver</option></select>
    <button onclick="reviseDay(${i})">Revise Day ${i + 1}</button></div>`;
}

async function reviseDay(i) {
  const keep = current.days.filter((_, k) => k !== i).flatMap(d => d.stops.map(s => s.id));
  try {
    const p = await api("/api/plan", { only: i, level: $("lvl" + i).value, keep, exclude: current.days[i].stops.map(s => s.id) });
    current.days[i] = p.days[0];
    render();
  } catch (err) { alert(err.message); }
}

function regenerate() { trip.exclude = [...shown]; generate(); }

async function revise() {
  const saved = { ...trip };
  Object.assign(trip, { budget: +$("newBudget").value, members: +$("newMembers").value, exclude: [] });
  try {
    const m = await api("/api/budget");
    if (!m.ok) { budgetPopup(m); trip = saved; return; }
    shown = []; generate();
  } catch (err) { trip = saved; alert(err.message); }
}

async function evaluatePlans() {
  $("scores").innerHTML = "<p>Running…</p>";
  try {
    const rows = await (await fetch("/api/evaluate")).json();
    const all = rows.flatMap(r => Object.values(r.checks));
    $("scores").innerHTML = `<h3>${all.filter(Boolean).length} of ${all.length} checks passed</h3>` +
      rows.map(r => `<h4>${r.name}</h4>` + Object.entries(r.checks).map(([k, v]) => `${v ? "✅ Pass" : "❌ Fail"}: ${esc(k)}<br>`).join("")).join("");
  } catch { $("scores").innerHTML = "<p>Could not run. Check the terminal.</p>"; }
}
function quick(place) { $("destination").value = place; show("form"); }
function lastTrip() {
  const saved = localStorage.getItem("lastTrip");
  if (!saved) return alert("No trip generated yet");
  show("result");
  $("result").innerHTML = saved.replace(/<button onclick="(revise|regenerate)[^>]*>[^<]*<\/button>|<select[\s\S]*?<\/select>/g, "");
}

function goAbout() { show("home"); $("about").scrollIntoView(); }
document.querySelectorAll('nav [data-go="home"]').forEach(a => a.addEventListener("click", () => window.scrollTo(0, 0)));
const panes = [...document.querySelectorAll("#home .pane")];
$("dots").innerHTML = panes.map(() => "<i></i>").join("");
const dots = [...document.querySelectorAll("#dots i")];
dots.forEach((d, i) => d.onclick = () => panes[i].scrollIntoView());
const watcher = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  e.target.classList.add("in");
  dots.forEach((d, i) => d.classList.toggle("on", panes[i] === e.target));
}), { threshold: 0.5 });
panes.forEach(p => watcher.observe(p));