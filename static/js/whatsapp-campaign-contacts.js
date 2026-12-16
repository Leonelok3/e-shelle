(() => {
  const refresh = document.getElementById("refresh-templates");
  if (!refresh) return;
  const status = document.getElementById("template-refresh-status");
  const prepare = document.getElementById("campaign-prepare");
  const warning = document.getElementById("campaign-template-warning");
  const form = document.getElementById("wa-campaign-form");
  const picker = () => document.getElementById("campaign-template-picker");

  function bind(previous = "", values = []) {
    const select = document.getElementById("meta-template");
    if (warning) warning.hidden = Boolean(select);
    if (prepare) prepare.disabled = !select;
    if (!select) return;
    if (previous) select.value = previous;
    const preview = document.getElementById("template-preview");
    const fields = document.getElementById("template-variables");
    function show(saved) {
      const option = select.selectedOptions[0];
      fields.replaceChildren();
      const inputs = [];
      function render() {
        const body = option?.dataset.preview || "";
        preview.hidden = !body;
        preview.style.whiteSpace = "pre-wrap";
        preview.textContent = body.replace(/\{\{(\d+)\}\}/g, (token, index) => inputs[index - 1]?.value || token);
      }
      for (let i = 0; i < Number(option?.dataset.parameters); i++) {
        const label = document.createElement("label");
        label.className = "wa-campaigns-field";
        label.textContent = "Variable " + (i + 1);
        const input = document.createElement("input");
        input.name = "template_value";
        input.required = true;
        input.placeholder = "{{prenom}}";
        input.value = saved[i] || "";
        input.addEventListener("input", render);
        inputs.push(input);
        label.append(input);
        fields.append(label);
      }
      render();
    }
    select.addEventListener("change", () => show([]));
    show(values);
  }

  refresh.hidden = false;
  bind();
  refresh.addEventListener("click", async () => {
    refresh.disabled = true;
    if (prepare) prepare.disabled = true;
    status.textContent = "…";
    try {
      const url = new URL(form.ownerDocument.location.href);
      url.searchParams.set("refresh_templates", "1");
      const response = await fetch(url, {cache: "no-store", redirect: "error"});
      if (!response.ok) throw new Error();
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = doc.getElementById("campaign-template-picker");
      if (!next) throw new Error();
      const key = form.elements.meta_template?.value;
      const values = Array.from(picker().querySelectorAll("input[name=template_value]"), input => input.value);
      picker().replaceWith(next);
      bind(key, values);
      status.textContent = next.querySelector("[role=alert]") ? refresh.dataset.error : refresh.dataset.success;
    } catch {
      status.textContent = refresh.dataset.error;
    } finally {
      refresh.disabled = false;
      if (prepare) prepare.disabled = !document.getElementById("meta-template");
    }
  });
})();

(() => {
  const section = document.getElementById("campaign-contacts");
  const search = document.getElementById("campaign-contact-search");
  if (!section || !search) return;

  const rows = Array.from(section.querySelectorAll("[data-phone]"));
  const noMatch = document.getElementById("campaign-contact-no-match");
  const count = document.getElementById("campaign-contact-count");
  const checkboxes = Array.from(section.querySelectorAll('input[name="contact_ids"]'));
  const digits = (value) => value.replace(/\D/g, "");
  const normalize = (value) => value.toLocaleLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const contacts = rows.map((row) => ({
    row,
    name: normalize(row.dataset.name),
    phone: digits(row.dataset.phone),
  }));

  search.closest("label").hidden = false;
  search.addEventListener("input", () => {
    const query = normalize(search.value.trim());
    const number = /^[+\d\s().-]+$/.test(query) ? digits(query) : "";
    let found = false;
    for (const { row, name, phone } of contacts) {
      const matches = name.includes(query) || Boolean(number && phone.includes(number));
      row.hidden = !matches;
      found ||= matches;
    }
    noMatch.hidden = found;
  });

  if (count) {
    count.closest("p").hidden = false;
    const updateCount = () => {
      count.textContent = checkboxes.filter((input) => input.checked).length;
    };
    section.addEventListener("change", updateCount);
    window.addEventListener("pageshow", updateCount);
    updateCount();
  }
})();
