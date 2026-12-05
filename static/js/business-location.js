(() => {
  const country = document.getElementById("id_country");
  const city = document.getElementById("id_city");
  const cityChoice = document.getElementById("business-city-choice");
  const cityLabel = city.labels[0];
  const customCityLabel = document.getElementById("business-custom-city-label");
  const district = document.getElementById("id_district");
  const districts = document.getElementById("business-district-suggestions");
  const locations = JSON.parse(document.getElementById("business-location-suggestions").textContent);
  const custom = "__custom__";
  const cityRequired = city.required;

  const key = (value) => value.trim().normalize("NFC").toLowerCase();
  const forCountry = (byCountry) => Object.hasOwn(byCountry, country.value) ? byCountry[country.value] : undefined;
  let selectedCity = key(city.value);

  function updateDistricts() {
    const byCity = forCountry(locations.districts) || {};
    const cityName = Object.keys(byCity).find((name) => key(name) === key(city.value));
    const suggestions = cityName ? byCity[cityName] : [];
    districts.replaceChildren(...suggestions.map((name) => new Option(name)));
  }

  function setCityEntry(hasChoices) {
    const customCity = hasChoices && cityChoice.value === custom;
    cityChoice.hidden = !hasChoices;
    cityChoice.disabled = !hasChoices;
    cityChoice.required = hasChoices && cityRequired;
    cityLabel.htmlFor = hasChoices ? cityChoice.id : city.id;
    city.hidden = hasChoices && !customCity;
    customCityLabel.hidden = !customCity;
    city.required = !city.hidden && (cityRequired || customCity);
  }

  function cityChanged() {
    if (key(city.value) !== selectedCity) {
      district.value = "";
      selectedCity = key(city.value);
    }
    updateDistricts();
  }

  function updateCities() {
    const suggestions = forCountry(locations.cities) || [];
    cityChoice.replaceChildren(
      new Option(cityChoice.dataset.placeholder, ""),
      ...suggestions.map((name) => new Option(name)),
      new Option(cityChoice.dataset.other, custom),
    );
    const knownCity = suggestions.find((name) => key(name) === key(city.value));
    cityChoice.value = knownCity || (city.value ? custom : "");
    setCityEntry(suggestions.length > 0);
    updateDistricts();
  }

  country.addEventListener("change", () => {
    city.value = "";
    district.value = "";
    selectedCity = "";
    updateCities();
  });
  cityChoice.addEventListener("change", () => {
    const useCustom = cityChoice.value === custom;
    city.value = useCustom ? "" : cityChoice.value;
    setCityEntry(true);
    cityChanged();
    if (useCustom) city.focus();
  });
  city.addEventListener("input", updateDistricts);
  city.addEventListener("change", cityChanged);
  updateCities();
})();
