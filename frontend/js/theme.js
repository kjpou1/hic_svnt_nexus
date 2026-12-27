// The style sheet follows `color-scheme`; "auto" leaves the choice to the system.
{
  const KEY = "nexus-theme";
  const SCHEMES = { auto: "", light: "light", dark: "dark" };

  const apply = (theme) => {
    document.documentElement.style.colorScheme = SCHEMES[theme];
  };

  let theme = "auto";
  try {
    const stored = localStorage.getItem(KEY);
    if (Object.hasOwn(SCHEMES, stored ?? "")) theme = stored;
  } catch {
    // Storage may be blocked; the choice then lasts until the page is reloaded.
  }
  apply(theme);

  document.addEventListener("DOMContentLoaded", () => {
    const choices = document.getElementById("theme");
    choices.querySelector(`[value="${theme}"]`).checked = true;
    choices.addEventListener("change", ({ target }) => {
      apply(target.value);
      try {
        localStorage.setItem(KEY, target.value);
      } catch {
        // See above.
      }
    });
  });
}
