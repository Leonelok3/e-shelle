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
