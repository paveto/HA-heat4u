# Heat4U pro Home Assistant

Integrace načte zařízení z vašeho účtu Heat4U a přidá tři tlačítka. Každé spustí akci z odpovídající pozice v **Heat4U → Nastavení → Rychlé akce**. Pokud později v aplikaci změníte akci, teplotu nebo délku boostu, další spuštění v Home Assistantu použije nové nastavení.

## Instalace

Integrace vyžaduje Home Assistant 2026.1 nebo novější.


- **HACS.** V HACS přidejte `https://github.com/paveto/HA-heat4u` jako vlastní repozitář v kategorii **Integration**, stáhněte Heat4U a restartujte Home Assistant. [Přidání vlastního repozitáře](https://www.hacs.dev/docs/faq/custom_repositories/)
- **Ručně.** Zkopírujte adresář `custom_components/heat4u` do `/config/custom_components/` a restartujte Home Assistant.

V Home Assistantu otevřete **Nastavení → Zařízení a služby → Přidat integraci → Heat4U**. Zadejte e-mail a heslo účtu Heat4U. Pokud má účet právo ovládat více zařízení, vyberte jedno z nich. Pro další zařízení přidejte další záznam integrace.

Home Assistant uchovává obnovovací token ve svém úložišti konfigurace. Heslo se použije pouze při přihlášení. Po vypršení nebo odvolání relace Home Assistant vyžádá nové přihlášení.

## Ovládání

### Uložená akční tlačítka

Přidejte entity **Akční tlačítko 1–3** na dashboard, zpřístupněte je v **HomeKit Bridge** nebo je v automatizaci spusťte akcí `button.press`. V Apple Domácnosti budou fungovat jako spouštěče zobrazené jako přepínače. [Podporované entity HomeKit Bridge](https://www.home-assistant.io/integrations/homekit/#supported-integrations)

Akce `heat4u.run_button` také umožňuje vybrat číslo pozice přímo v editoru automatizace. Pokud je na pozici vypnutí čerpadla nebo režim `off`, spusťte ji s volbou **Potvrdit vypnutí**. Běžný stisk entity takovou akci neodešle.

### Přímé volání

V **Vývojářské nástroje → Akce** vyberte **Heat4U: Spustit operaci** (`heat4u.run_action`), zařízení, operaci a její parametry. Home Assistant doplní `config_entry_id` z výběru zařízení. Příklad topného boostu na dvě hodiny:

```yaml
action: heat4u.run_action
data:
  config_entry_id: VAS_ZAZNAM_INTEGRACE
  operation: heatingBoost
  temperature: 23
  duration_minutes: 120
```

| Operace | Parametry |
| --- | --- |
| `heatingSetpoint`, `heatingCircuit2Setpoint`, `dhwSetpoint`, `seasonEndTemp`, `acSetpoint` | `temperature` ve °C |
| `heatingBoost` | `temperature` a `duration_minutes` od 15 do 1440 po 15 minutách |
| `dhwBoost` | `temperature`. Heat4U automaticky ukončí boost po 4 hodinách |
| `fireplace`, `acPower` | `mode` podle potřeby `on`, `off` nebo `toggle` |
| `antiSepsis` | `enabled: true` spustí cyklus, `enabled: false` ukončí probíhající cyklus |
| `holiday` | `enabled: true` zahájí dovolenou, `enabled: false` ji ukončí. Pro start zadejte `return_at` a případně `delta_c`, nebo použijte předvolbu integrace |
| `powerOff` | Vypne provozní režim zařízení |
| `operationMode` | `value` z `off`, `auto`, `heatpumponly`, `bivalenceonly` nebo `cooling` podle zařízení |
| `regulationMode` | `value` z `acondtherm`, `ekviterm` nebo `standard` |
| `acFanSpeed` | `value` z `auto`, `low`, `medium`, `high` nebo `turbo` |
| `silentMode`, `winterSeasonEnabled`, `hdoDisableDhwHeating`, `hdoDisableHeating`, `hdoDisableBivalence`, `acQuickCooling`, `acEcoMode`, `acVerticalSwing`, `acHorizontalSwing` | `enabled: true` nebo `enabled: false` |

Předvolbu dovolené nastavíte v možnostech integrace. Obsahuje počet hodin do návratu a útlum teploty. Uložené tlačítko ukončí aktivní dovolenou. S předvolbou ji také může spustit. Ukončení probíhající antisepsy je samostatné volání `heat4u.run_action` s `operation: antiSepsis` a `enabled: false`.

Dostupnost se řídí stavem zařízení a aktuálními možnostmi Heat4U API. Rychlé chlazení, eco režim a samostatné svislé a vodorovné natáčení lamel vyžadují odpovídající podporu API. Backend Heat4U, který byl k dispozici při vývoji, tyto čtyři klíče samostatně neposkytoval.

Pokud výsledek zápisu není potvrzený, zkontrolujte skutečný stav v aplikaci Heat4U. Integrace nejistý zápis automaticky neopakuje.

## Testy

```sh
python -m pip install homeassistant
python -m unittest discover -s tests -v
```

Testy spouštějí Home Assistant s místním simulovaným API. Nepotřebují účet Heat4U ani fyzické zařízení.
