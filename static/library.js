"use strict";

const menu = document.querySelector(".menu-toggle");
const sidebar = document.querySelector(".sidebar");
menu?.addEventListener("click", () => {
  const open = menu.getAttribute("aria-expanded") !== "true";
  menu.setAttribute("aria-expanded", String(open));
  sidebar.classList.toggle("is-open", open);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && sidebar?.classList.contains("is-open")) {
    menu.click();
    menu.focus();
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
