"use strict";

const menu = document.querySelector(".menu-toggle");
const sidebar = document.querySelector(".sidebar");
const backdrop = document.querySelector(".mobile-backdrop");
const phoneLayout = window.matchMedia("(max-width: 760px)");

function toggleMenu(open, restoreFocus = false) {
  menu.setAttribute("aria-expanded", String(open));
  sidebar.classList.toggle("is-open", open);
  backdrop.hidden = !open;
  document.body.classList.toggle("menu-open", open);
  if (open) (sidebar.querySelector("[aria-current]") || sidebar.querySelector("a")).focus();
  if (restoreFocus) menu.focus();
}

menu?.addEventListener("click", () => toggleMenu(menu.getAttribute("aria-expanded") !== "true"));
backdrop?.addEventListener("click", () => toggleMenu(false, true));
phoneLayout.addEventListener("change", () => {
  if (sidebar?.classList.contains("is-open")) toggleMenu(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && sidebar?.classList.contains("is-open")) {
    toggleMenu(false, true);
  }
});
document.addEventListener("focusin", (event) => {
  if (sidebar?.classList.contains("is-open") && !sidebar.contains(event.target) && event.target !== menu) {
    toggleMenu(false);
  }
});
document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});
document.querySelectorAll("time[data-date]").forEach((element) => {
  const date = new Date(element.dataset.date);
  if (!Number.isNaN(date.getTime())) {
    element.textContent = new Intl.DateTimeFormat("tr-TR", {
      dateStyle: "medium", timeStyle: "short", timeZone: "Europe/Istanbul",
    }).format(date);
  }
});

if (document.body.dataset.lease) {
  const refresh = () => fetch(document.body.dataset.lease, {
    cache: "no-store", credentials: "same-origin",
  }).catch(() => {});
  window.setInterval(refresh, 30_000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
}
