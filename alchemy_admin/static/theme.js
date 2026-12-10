// Loaded in <head> so the saved theme applies before the first paint.
const applyTheme = () => {
  const saved = localStorage.getItem("aa-theme");
  const dark = saved && saved !== "auto" ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.classList.toggle("dark", dark);
};
applyTheme();
