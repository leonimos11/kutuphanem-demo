"use strict";

(() => {
  const key = "kutuphanem-theme";
  const root = document.documentElement;
  const meta = document.querySelector('meta[name="theme-color"]');

  const apply = (theme) => {
    root.dataset.theme = theme;
    if (meta) meta.content = theme === "dark" ? "#171a21" : "#f3f1eb";
  };

  const read = () => {
    try {
      return localStorage.getItem(key) === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  };

  const syncChoice = () => {
    document.querySelectorAll('input[name="library-theme"]').forEach((choice) => {
      choice.checked = choice.value === root.dataset.theme;
    });
  };

  apply(read());
  document.addEventListener("DOMContentLoaded", syncChoice);
  window.addEventListener("pageshow", () => {
    apply(read());
    syncChoice();
  });
  window.addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) {
      apply(read());
      syncChoice();
    }
  });
  document.addEventListener("change", (event) => {
    if (!event.target.matches('input[name="library-theme"]')) return;
    const status = document.querySelector(".theme-status");
    const theme = event.target.value;
    apply(theme);
    try {
      localStorage.setItem(key, theme);
      status.hidden = true;
    } catch {
      status.hidden = false;
    }
  });
})();
