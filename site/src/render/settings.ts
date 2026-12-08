import { copy, sectionLinks, settingsCopy } from "../content";
import type { Preferences, ReaderSection, Theme } from "../prefs";
import { element } from "./dom";

interface SettingsActions {
  visible: (id: ReaderSection, visible: boolean) => void;
  theme: (theme: Theme) => void;
  remember: (remember: boolean) => void;
  clear: () => void;
}

function textButton(text: string, action: () => void): HTMLButtonElement {
  const button = element("button", "t-ui", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function checkbox(text: string, change: (checked: boolean) => void) {
  const label = element("label", "setting-checkbox");
  const input = element("input");
  input.type = "checkbox";
  input.addEventListener("change", () => {
    change(input.checked);
  });
  label.append(input, text);
  return { label, input };
}

function renderStorageConsent(answer: (remember: boolean) => void): HTMLElement {
  const line = element("div", "storage-consent t-meta");
  const buttons = element("span", "consent-options");
  buttons.append(
    textButton(settingsCopy.yes, () => {
      answer(true);
    }),
    copy.separator,
    textButton(settingsCopy.no, () => {
      answer(false);
    }),
  );
  line.append(settingsCopy.consent, buttons);
  return line;
}

export function renderSettings(actions: SettingsActions) {
  const dialog = element("dialog", "settings-sheet t-ui");
  const panel = element("div", "settings-panel");
  const heading = element("h2", "t-section-title", copy.settings);
  heading.id = "settings-title";
  dialog.setAttribute("aria-labelledby", heading.id);

  const sections = element("fieldset");
  const sectionsHelp = element("p", "t-meta", settingsCopy.sectionsHelp);
  sectionsHelp.id = "settings-sections-help";
  sections.setAttribute("aria-describedby", sectionsHelp.id);
  sections.append(element("legend", "t-section-title", copy.navLabel), sectionsHelp);
  const sectionOptions = sectionLinks.map(({ id, name }) => {
    const { label, input } = checkbox(name, (visible) => {
      actions.visible(id, visible);
    });
    sections.append(label);
    return { id, input };
  });

  const themes = element("fieldset");
  themes.append(element("legend", "t-section-title", settingsCopy.theme));
  const themeChoices = element("div", "theme-choices");
  const themeOptions = (["device", "light", "dark"] as const).map((theme) => {
    const button = textButton(theme === "device" ? settingsCopy.device : copy[theme], () => {
      actions.theme(theme);
    });
    themeChoices.append(button);
    return { theme, button };
  });
  themes.append(themeChoices);

  const storage = element("div");
  const remember = checkbox(settingsCopy.remember, actions.remember);
  const consent = renderStorageConsent((allowed) => {
    actions.remember(allowed);
    remember.input.focus();
  });
  const rememberHelp = element("p", "t-meta", settingsCopy.rememberHelp);
  rememberHelp.id = "settings-remember-help";
  remember.input.setAttribute("aria-describedby", rememberHelp.id);
  storage.append(consent, remember.label, rememberHelp);

  const feedback = element("span", "t-meta");
  feedback.setAttribute("role", "status");
  const clear = textButton(settingsCopy.clear, () => {
    actions.clear();
    feedback.textContent = settingsCopy.cleared;
  });
  const done = textButton(settingsCopy.done, () => {
    dialog.close();
  });
  const footer = element("div", "settings-actions");
  footer.append(clear, feedback, done);
  panel.append(heading, sections, themes, storage, footer);
  dialog.append(panel);

  const first = sectionOptions[0]?.input;
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || first === undefined) return;
    const edge = event.shiftKey ? first : done;
    if (document.activeElement !== edge) return;
    event.preventDefault();
    (event.shiftKey ? done : first).focus();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });

  return {
    dialog,
    show(): void {
      dialog.showModal();
      first?.focus();
    },
    update(prefs: Preferences): void {
      for (const { id, input } of sectionOptions) input.checked = !prefs.hidden.includes(id);
      for (const { theme, button } of themeOptions)
        button.setAttribute("aria-pressed", String(theme === prefs.theme));
      remember.input.checked = prefs.consent === "allowed";
      consent.hidden = prefs.consent !== "unanswered";
      feedback.textContent = "";
    },
  };
}
