// Picks light or dark before the first paint (loaded by Django's head.html,
// without defer, so it runs before the page renders): the theme saved by the
// app's toggle (localStorage "literev-theme", see src/hooks/use-theme.tsx),
// else the system preference. A file, not an inline script, so the
// Content-Security-Policy can allow same-origin scripts only.
(function () {
  var theme = null;
  try {
    theme = window.localStorage.getItem("literev-theme");
  } catch (error) {}
  if (theme !== "light" && theme !== "dark") {
    theme = window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }
  document.documentElement.classList.toggle("dark", theme === "dark");
  document.documentElement.style.colorScheme = theme;
})();
