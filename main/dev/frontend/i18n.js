const siteLanguage = (() => {
  const storageKey = "gdesvet.language";
  const locales = { ru: "ru-RU", en: "en-GB", ky: "ky-KG" };
  // Russian, English, Kyrgyz
  const labels = {
    language: ["Язык сайта", "Site language", "Сайттын тили"],
    mapTitle: ["GdeSvet — отключения в Бишкеке", "GdeSvet — outages in Bishkek", "GdeSvet — Бишкектеги өчүрүүлөр"],
    brandSubtitle: ["Карта отключений · Бишкек", "Outage map · Bishkek", "Өчүрүүлөр картасы · Бишкек"],
    homeLabel: ["GdeSvet, карта отключений", "GdeSvet, outage map", "GdeSvet, өчүрүүлөр картасы"],
    search: ["Улица, дом или микрорайон", "Street, house or neighbourhood", "Көчө, үй же кичи район"],
    resource: ["Ресурс", "Service", "Кызмат"],
    electricity: ["Свет", "Power", "Жарык"],
    electricityFull: ["Электричество", "Electricity", "Электр энергиясы"],
    water: ["Вода", "Water", "Суу"],
    heating: ["Отопление", "Heating", "Жылытуу"],
    heat: ["Тепло", "Heat", "Жылуулук"],
    gas: ["Газ", "Gas", "Газ"],
    period: ["Период", "Period", "Мезгил"],
    today: ["Сегодня", "Today", "Бүгүн"],
    tomorrow: ["Завтра", "Tomorrow", "Эртең"],
    week: ["Неделя", "Week", "Апта"],
    analytics: ["Аналитика", "Analytics", "Талдоо"],
    loading: ["Загрузка…", "Loading…", "Жүктөлүүдө…"],
    telegram: ["Уведомления в Telegram", "Telegram notifications", "Telegram билдирмелери"],
    outages: ["Отключения", "Outages", "Өчүрүүлөр"],
    list: ["Список", "List", "Тизме"],
    map: ["Карта", "Map", "Карта"],
    toggleView: ["Переключить карту и список", "Switch between map and list", "Карта менен тизмени которуу"],
    closeList: ["Закрыть список", "Close list", "Тизмени жабуу"],
    endOfList: ["Это все отключения", "End of outage list", "Тизмедеги өчүрүүлөр бүттү"],
    plannedOutage: ["Плановое отключение", "Planned outage", "Пландык өчүрүү"],
    emergency: ["Авария", "Emergency", "Авария"],
    outageDetails: ["Подробности об отключении", "Outage details", "Өчүрүү тууралуу маалымат"],
    planned: ["Скоро", "Upcoming", "Алдыда"],
    active: ["Идёт", "Ongoing", "Учурда"],
    finished: ["Завершено", "Ended", "Аяктады"],
    activeNow: ["Идёт сейчас", "Ongoing now", "Учурда жүрүп жатат"],
    scheduled: ["В планах", "Planned", "Пландалган"],
    noTime: ["время не указано", "time not specified", "убактысы көрсөтүлгөн эмес"],
    fromTime: ["С {value}", "From {value}", "Саат {value} баштап"],
    source: ["Источник", "Source", "Булак"],
    serverOffline: ["Нет связи с сервером", "Server unavailable", "Сервер менен байланыш жок"],
    outagesFailed: ["Данные об отключениях не загрузились", "Outage data could not be loaded", "Өчүрүүлөр тууралуу маалымат жүктөлгөн жок"],
    noMatches: ["Ничего не найдено", "No matches found", "Эч нерсе табылган жок"],
    emptyToday: ["На сегодня пока нет данных об отключениях", "No outage data for today yet", "Бүгүнкү өчүрүүлөр тууралуу маалымат жок"],
    emptyTomorrow: ["На завтра пока нет данных об отключениях", "No outage data for tomorrow yet", "Эртеңки өчүрүүлөр тууралуу маалымат жок"],
    emptyWeek: ["На этой неделе пока нет данных об отключениях", "No outage data for this week yet", "Бул аптадагы өчүрүүлөр тууралуу маалымат жок"],
    countToday: ["На сегодня отключений: {value}", "Outages today: {value}", "Бүгүнкү өчүрүүлөр: {value}"],
    countTomorrow: ["На завтра отключений: {value}", "Outages tomorrow: {value}", "Эртеңки өчүрүүлөр: {value}"],
    countWeek: ["На этой неделе отключений: {value}", "Outages this week: {value}", "Бул аптадагы өчүрүүлөр: {value}"],
    pickResource: ["Выберите ресурс, чтобы увидеть список", "Choose a service to see the list", "Тизмени көрүү үчүн кызматты тандаңыз"],
    notMapped: ["Нет на карте", "Not on the map", "Картада жок"],
    approximate: ["Ориентир", "Approximate", "Болжолдуу жер"],
    missingPoint: ["Для этого отключения нет точки на карте", "This outage has no map location", "Бул өчүрүүнүн картада белгиси жок"],
    minutes: ["{value} мин", "{value} min", "{value} мүн"],
    hours: ["{value} ч", "{value} h", "{value} саат"],
    days: ["{value} дн.", "{value} d", "{value} күн"],
    beginsIn: ["Начнётся через {value}", "Starts in {value}", "{value} кийин башталат"],
    noRestorationTime: ["Время восстановления не указано", "Restoration time not specified", "Калыбына келүү убактысы көрсөтүлгөн эмес"],
    restoresIn: ["До восстановления · {value}", "Until restoration · {value}", "Калыбына келгенге чейин · {value}"],
    expected: ["ожидается", "estimated", "күтүлүүдө"],
    notSpecified: ["не указано", "not specified", "көрсөтүлгөн эмес"],
    close: ["Закрыть", "Close", "Жабуу"],
    plannedKind: ["Плановое", "Planned", "Пландык"],
    start: ["Начало", "Start", "Башталышы"],
    restoration: ["Восстановление", "Restoration", "Калыбына келүү"],
    reason: ["Причина", "Reason", "Себеби"],
    updated: ["Обновлено {value}", "Updated at {value}", "Жаңыртылды · {value}"],
    loadFailed: ["Не удалось загрузить данные", "Could not load data", "Маалымат жүктөлгөн жок"],
    offline: ["Нет связи", "Offline", "Байланыш жок"],
    zoomIn: ["Увеличить масштаб", "Zoom in", "Чоңойтуу"],
    zoomOut: ["Уменьшить масштаб", "Zoom out", "Кичирейтүү"],
    analyticsPageTitle: ["Аналитика отключений · GdeSvet", "Outage analytics · GdeSvet", "Өчүрүүлөрдү талдоо · GdeSvet"],
    analyticsTitle: ["Аналитика отключений", "Outage analytics", "Өчүрүүлөрдү талдоо"],
    backToMap: ["← К карте", "← Back to map", "← Картага"],
    sevenDays: ["7 дней", "7 days", "7 күн"],
    thirtyDays: ["30 дней", "30 days", "30 күн"],
    allServices: ["Все ресурсы", "All services", "Бардык кызматтар"],
    loadingStats: ["Загрузка статистики…", "Loading statistics…", "Статистика жүктөлүүдө…"],
    retry: ["Повторить загрузку", "Try again", "Кайра жүктөө"],
    summary: ["Сводка отключений", "Outage summary", "Өчүрүүлөрдүн жыйынтыгы"],
    withinPeriod: ["За период", "In period", "Мезгил ичинде"],
    allDatesNote: ["Текущие и запланированные отключения показаны по всем датам.", "Ongoing and planned outages include all dates.", "Учурдагы жана пландалган өчүрүүлөр бардык даталар боюнча көрсөтүлөт."],
    averageDuration: ["Средняя длительность", "Average duration", "Орточо узактык"],
    dailyTitle: ["Отключения по дням", "Outages by day", "Күндөр боюнча өчүрүүлөр"],
    dailyNote: ["Каждый столбец показывает, сколько отключений затронули этот день по времени Бишкека.", "Each bar shows how many outages affected that day in Bishkek time.", "Ар бир мамыча Бишкек убактысы боюнча ошол күндөгү өчүрүүлөрдүн санын көрсөтөт."],
    chartLabel: ["Данные по дням", "Daily data", "Күндөр боюнча маалымат"],
    legendLabel: ["Цвета ресурсов", "Service colours", "Кызматтардын түстөрү"],
    byService: ["Отключения по ресурсам", "Outages by service", "Кызматтар боюнча өчүрүүлөр"],
    topAreas: ["Топ-5 районов и жилмассивов", "Top 5 neighbourhoods and residential areas", "Алдыңкы 5 район жана конуш"],
    topAreasNote: ["В рейтинг входят отключения, для которых удалось определить район.", "The ranking includes outages with an identified area.", "Тизмеге аймагы аныкталган өчүрүүлөр кирет."],
    noAreas: ["За этот период нет отключений с определённым районом.", "No outages with an identified area in this period.", "Бул мезгилде аймагы аныкталган өчүрүүлөр жок."],
    analyticsSource: ["Статистика по объявлениям НЭСК, мэрии Бишкека и Газпрома", "Statistics based on notices from NESK, Bishkek City Hall and Gazprom", "Статистика УЭТКнын, Бишкек мэриясынын жана Газпромдун жарыяларына негизделген"],
    noData: ["Нет данных", "No data", "Маалымат жок"],
    durationNote: ["Среднее появится, когда в объявлениях будут указаны время начала и окончания.", "The average is available when notices give both start and end times.", "Жарыяларда башталыш жана аяктоо убактысы көрсөтүлсө, орточо узактык эсептелет."],
    durationCount: ["Записей с указанным временем начала и окончания: {value}.", "Records with start and end times: {value}.", "Башталыш жана аяктоо убактысы көрсөтүлгөн жазуулар: {value}."],
    dayCount: ["Отключений: {value}", "Outages: {value}", "Өчүрүүлөр: {value}"],
    noOutagesInPeriod: ["За этот период нет опубликованных отключений.", "No published outages for this period.", "Бул мезгилге жарыяланган өчүрүүлөр жок."],
    statsFailed: ["Не удалось загрузить статистику.", "Could not load statistics.", "Статистика жүктөлгөн жок."],
  };

  const picker = document.getElementById("site-language");
  let language = "ru";
  try {
    const saved = localStorage.getItem(storageKey);
    if (Object.hasOwn(locales, saved)) language = saved;
  } catch {
    // The selector still works when browser storage is blocked.
  }

  function t(key, value) {
    const index = language === "ru" ? 0 : language === "en" ? 1 : 2;
    const label = labels[key][index];
    return value === undefined ? label : label.replace("{value}", () => value);
  }

  function apply() {
    document.documentElement.lang = language;
    picker.value = language;
    document.querySelectorAll("[data-i18n]").forEach(element => {
      element.textContent = t(element.dataset.i18n);
    });
    document.querySelectorAll("[data-i18n-label]").forEach(element => {
      element.setAttribute("aria-label", t(element.dataset.i18nLabel));
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach(element => {
      element.placeholder = t(element.dataset.i18nPlaceholder);
    });
  }

  picker.addEventListener("change", () => {
    if (!Object.hasOwn(locales, picker.value) || picker.value === language) return;
    language = picker.value;
    try { localStorage.setItem(storageKey, language); } catch {}
    apply();
    document.dispatchEvent(new Event("gdesvet:languagechange"));
  });

  apply();
  return { t, get locale() { return locales[language]; } };
})();
