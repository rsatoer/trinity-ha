# Trinity voor Home Assistant

De Home Assistant-integratie voor de **Trinity**-app: wandtablets (en oude telefoons) met Trinity worden een apparaat in Home Assistant, met entities en acties. De integratie zet de camera van de tablet ook zelf in Frigate, haalt nieuwe versies van de app op en laat Trinity praten vanuit een automation.

| | |
| --- | --- |
| ![Trinity › Geavanceerd › Home Assistant](docs/afbeeldingen/instellingen-home-assistant.png) | ![Trinity › Specifiek › Security camera](docs/afbeeldingen/instellingen-security-camera.png) |
| De koppeling in de app (Geavanceerd › Home Assistant) | De camera in de app (Specifiek › Security camera) |

*Nagetekende schermen uit het handboek van de app; de oranje nummers verwijzen naar de uitleg daar.*

## Hoe het werkt

De tablet heeft al een ingelogde verbinding met Home Assistant (voor de bewegingssensoren die het scherm wekken). Over die verbinding meldt de tablet zich bij deze integratie. Voor de koppeling is dus geen extra server of poort op de tablet nodig. Alleen het live camerabeeld komt via een eigen stream van de tablet (RTSP, poort 8554, alleen op het eigen netwerk); het adres en wachtwoord daarvan krijgt de integratie vanzelf.

1. Je voegt de integratie één keer toe.
2. Een tablet met Trinity die bij deze Home Assistant is ingelogd, meldt zich vanzelf en verschijnt bij **Ontdekt**.
3. Je bevestigt met de zescijferige code die op de tablet staat. Die zie je in Trinity › Instellingen › Geavanceerd › Home Assistant, of in de melding van Trinity.

## Installeren

1. In HACS: **⋮ › Aangepaste repositories**, voeg `https://github.com/rsatoer/trinity-ha` toe met type **Integratie**.
2. Installeer **Trinity** en herstart Home Assistant.
3. **Instellingen › Apparaten en diensten › Integratie toevoegen › Trinity**.
4. Wacht tot de tablet bij **Ontdekt** verschijnt (dat kan tot twee minuten duren). Kies **Toevoegen** en vul de code van de tablet in.

## Wat je krijgt per tablet

| Entity | Soort | Wat |
| --- | --- | --- |
| Scherm | switch | Scherm aan (Trinity in beeld) of uit. Voor uit is apparaatbeheer op de tablet nodig. |
| Wekken bij beweging | switch (configuratie) | Uit: bewegingssensoren en de camera zetten het scherm niet meer aan. Camerabeweging blijft gemeld. |
| Camera | camera | Momentopname van de camera van de tablet; live beeld als op de tablet Specifiek › Security camera › Stream aan staat. Alleen als de camera op de tablet aan staat. |
| Foute code | image | De foto die de tablet maakte bij de laatste foute alarmcode (zie Alarm). Na een herstart van HA de laatste uit Media. Alleen bij een wandpaneel: alleen dat heeft een alarmscherm. |
| Uitgeschakeld | image | De foto bij het laatste uitschakelen op het alarmscherm, met in `naam` wie het deed (zie Alarm). Alleen bij een wandpaneel. |
| Frigate | switch (configuratie) | Aan: de camera van de tablet staat in Frigate (via go2rtc, met detectie en opnemen). Uit: de integratie haalt hem eruit. Attributen: `camera`, `detectiemaat`, `streammaat`, `geluid` en bij een probleem `fout`. Je zet hem ook aan of uit in de app (Security camera › Frigate). |
| Helderheid | number | De helderheid die de tablet nu gebruikt. Instellen zet de tablet op een vaste helderheid. |
| Pagina | select | De pagina die in beeld is; kies een andere om te wisselen. |
| Rol | sensor | Wandpaneel, achtergrond of smartspeaker |
| Lichtsterkte | sensor | De lichtsensor van de tablet (lux) |
| Batterij | sensor | Batterijpercentage |
| Laden | binary_sensor | Of de tablet laadt |
| Camerabeweging | binary_sensor | Beweging gezien door de camera van de tablet (boven de melddrempel). Alleen als de camera op de tablet aan staat. |
| Camera actief | binary_sensor (diagnose) | Of de camera nu aan staat: om te kijken (standaard alleen met het scherm uit of gedimd), voor de stream of voor een foto |
| Camera wakker | binary_sensor | Camera op afroep: of hij wakker is, met `tot` (wanneer hij weer gaat slapen) en `door` (wat hem wekte). Alleen als de camera op de tablet op afroep staat. |
| Camera herstarten | button (configuratie) | Start de camera van de tablet opnieuw, bijvoorbeeld als het beeld in Frigate wegvalt (zie Camera). |
| Trinity-app | update | Een nieuwe versie van de app installeren op de tablet. Alleen met een GitHub-token bij de opties (zie Updates). |
| Stream bekeken | binary_sensor (diagnose) | Of iemand nu naar de stream kijkt (HA zelf, Frigate, VLC), met het aantal kijkers. Alleen als de stream aan staat. |
| Android-versie, Beveiligingspatch, Laatste herstart, App-versie | sensor (diagnose) | Systeeminformatie, bijvoorbeeld voor een melding na een herstart |

### Acties

- **Trinity: Toon pagina** (`trinity.toon_pagina`): toont een pagina, gekozen op naam of id. De rotatie gaat daarna vanaf die pagina verder.
- **Trinity: Herlaad pagina** (`trinity.herlaad_pagina`): laadt een pagina opnieuw. Laat je de pagina leeg, dan herlaadt de pagina die nu in beeld is.
- **Trinity: Camera wekken** (`trinity.camera_wekken`): wekt een camera op afroep voor een aantal minuten (standaard 5). Staat de camera niet op afroep, dan doet het niets.
- **Trinity: Zeg** (`trinity.zeg`): de tablet spreekt een vaste tekst uit, met de stem en de visual van de assistent. Zie Assistent.
- **Trinity: Vraag aan Trinity** (`trinity.vraag`): de tablet stelt een tekst als vraag aan Trinity en spreekt het antwoord uit. Zie Assistent.

```yaml
action: trinity.toon_pagina
data:
  tablet: <apparaat-id van de tablet>
  pagina: Dashboard
```

## Camera

Een momentopname vraagt de integratie aan de tablet; die zet de camera daarvoor zo nodig even aan. Een foto van minder dan vijf seconden oud gaat opnieuw mee, zodat een dashboard de camera niet steeds aanzet.

Live beeld komt van de stream van de tablet. Zet die aan in Trinity › Instellingen › Specifiek › Security camera. Daar staat ook het adres met wachtwoord, en een groot live beeld om de camera te richten. In Frigate zet je hem met de schakelaar **Frigate** (in HA of in de app); een voorbeeld-config is niet meer nodig. Zet poort 8554 nooit open naar internet.

### Camera herstarten

Android geeft de camera alleen aan een app die net in beeld was. Na een update, een herstart van de tablet of nadat Android de app heeft gestopt, zet Trinity daarom zelf het scherm een paar seconden aan op de laagste helderheid, start de camera en gaat terug. Met een pincode blijft het toestel op slot. De knop **Camera herstarten** doet hetzelfde op afroep. Daarvoor heeft Trinity op de tablet het recht *Weergeven over andere apps* nodig, en voor het scherm weer uit het recht apparaatbeheer.

### Camera op afroep

Kies in Trinity bij Specifiek › Security camera › Wanneer kijken voor **Op afroep**. De camera en de stream slapen dan tot:

- een van de gekozen sensoren in HA aan gaat (PIR, radar, deurcontact). Trinity volgt ze zelf; een automatisering is niet nodig. Kies je er een alarmpaneel bij, dan tellen de sensoren alleen als het alarm in een van de gekozen standen staat (de inloopvertraging en een alarm dat afgaat tellen altijd);
- je in HA live beeld opent (vijf minuten);
- een automatisering de actie `trinity.camera_wekken` gebruikt.

Na de laatste melding blijft de camera nog de nalooptijd wakker. Van de melding tot het eerste beeld duurt het 2 tot 4 seconden. Zolang de camera slaapt:

- neemt de stream geen kijkers aan;
- geeft de entity Camera de laatste foto, zonder de camera te wekken;
- staat de camera in Frigate uit. Trinity zet hem tijdens het draaien uit en weer aan (via de websocket van Frigate), zonder de config te veranderen.

### Frigate

Frigate decodeert een Trinity-camera zonder hardwareversnelling (`hwaccel_args: []`). De stream is klein, en met de VAAPI-decoder liep ffmpeg met deze streams om de paar minuten vast. Een camera die Trinity eerder toevoegde, krijgt dat één keer alsnog; het geldt na de volgende herstart van Frigate.

**Geluid.** Staat in Trinity › Specifiek › Security camera "Geluid in de stream" aan, dan heeft de stream een tweede spoor met het geluid van de microfoon (AAC, 16 kHz mono). Trinity zet de camera in Frigate dan op opnemen met geluid (`output_args.record: preset-record-generic-audio-copy`), en weer terug als je het uitzet. Dat geldt na de volgende herstart van Frigate. De schakelaar Frigate laat in `geluid` zien hoe het nu staat.

## Alarm

Staat in Trinity bij Specifiek › Alarm een alarmpaneel ingesteld (bijvoorbeeld Alarmo), dan toont het wandpaneel zolang het alarm aan staat alleen een toetsenblok. De code gaat naar Home Assistant; het alarmpaneel controleert hem, de tablet kent hem niet. Zet in Alarmo daarom een code verplicht bij uitschakelen.

Bij een foute code stuurt de tablet een gebeurtenis naar deze integratie en, met de cameramodule aan, een foto. De integratie wacht tot acht seconden op die foto, zet hem in de entity **Foute code** en stuurt dan het event `trinity_foute_code`:

| Veld | Wat |
| --- | --- |
| `device_id` | Het apparaat van de tablet |
| `tablet` | De naam van de tablet |
| `alarm` | Het alarmpaneel, bijvoorbeeld `alarm_control_panel.alarmo` |
| `poging`, `max` | De hoeveelste foute code dit is, en na hoeveel het alarm afgaat (0 = nooit) |
| `te_vaak` | `true` als het alarm daardoor nu afgaat |
| `foto` | De image-entity met de foto, of `null` als er geen foto is |
| `foto_media` | De foto in Media (`media-source://…`), of `null` |
| `opname` | `video` of `geluid` als er nog een clip volgt (event `trinity_opname`), anders `null` |

Een pushmelding met de foto:

```yaml
triggers:
  - trigger: event
    event_type: trinity_foute_code
actions:
  - action: notify.mobile_app_telefoon_robert
    data:
      title: "Foute alarmcode op {{ trigger.event.data.tablet }}"
      message: >-
        Poging {{ trigger.event.data.poging }}{% if trigger.event.data.te_vaak %}: het alarm gaat af{% endif %}
      data:
        image: "{{ '/api/image_proxy/' ~ trigger.event.data.foto if trigger.event.data.foto else '' }}"
```

### Opnames in Media

In Trinity (Specifiek › Alarm) kies je wat de tablet vastlegt bij een foute code: een foto, beeld, beeld en geluid, of alleen geluid. Er gaat altijd een foto mee. Een clip duurt standaard tien seconden en begint, als de camera al aan staat, een paar seconden vóór de foute code. Beeld kan alleen met de stream aan (Specifiek › Security camera).

Alles komt in de mediamap van HA, per tablet: HA › Media › My media › trinity › (tablet). De bestanden heten naar de tijd, bijvoorbeeld `2026-12-13_15-31-05_foute-code.mp4`. In de opties van Trinity (Instellingen › Apparaten en diensten › Trinity › Configureren) staat hoe lang ze bewaard blijven: standaard 30 dagen, 0 is altijd.

Is een clip binnen, dan volgt het event `trinity_opname` met `device_id`, `tablet`, `aanleiding` (`foute_code`), `soort` (`video` of `geluid`), `bestand` (het pad), `media` (`media-source://…`) en `grootte` (bytes).

### Uitschakelen op het alarmscherm

Wordt het alarm op het alarmscherm uitgeschakeld, dan stuurt de tablet het event `trinity_uitgeschakeld`. Staat "Foto bij uitschakelen" aan, dan maakt hij er een foto bij; die komt in de entity **Uitgeschakeld** en in Media, met de naam erbij (`…_uitgeschakeld_Salina.jpg`). De naam is die van de gebruiker bij de code in het alarmpaneel (`changed_by` van Alarmo).

| Veld | Wat |
| --- | --- |
| `device_id`, `tablet` | Het apparaat en de naam van de tablet |
| `alarm` | Het alarmpaneel |
| `naam` | Wie uitschakelde (de gebruiker in Alarmo), of `null` |
| `foto`, `foto_media` | De image-entity en de foto in Media, of `null` |

## Assistent: Trinity laten praten

Met `trinity.zeg` en `trinity.vraag` laat een automation de tablet praten, met de visual erbij. Wil je begroetingen per persoon en per moment zonder zelf automations te schrijven, kijk dan naar [trinity-begroeting](https://github.com/rsatoer/trinity-begroeting). Het antwoord klinkt waar Trinity het ook anders laat klinken (op de tablet of een speaker, zie hieronder). Loopt er al een gesprek, dan slaat de tablet de opdracht over.

- `trinity.zeg`: een vaste tekst, uitgesproken met de stem van de assistent. Geen AI.
- `trinity.vraag`: de tekst gaat als vraag naar Trinity. Daarna luistert de tablet even (`luisteren`, standaard aan), zodat je zonder wekwoord kunt reageren; dat is hetzelfde gesprek. Reageert de assistent niet (een storing, of geen antwoord binnen tien seconden), dan spreekt de tablet `reserve_tekst` uit, met de visual van het alternatief. Zonder `reserve_tekst` zegt hij dan niets.

Geef Trinity alleen echte waarden mee, uit je sensoren, en zeg erbij dat hij geen andere getallen mag verzinnen. Een begroeting bij het uitschakelen:

```yaml
triggers:
  - trigger: state
    entity_id: alarm_control_panel.alarmo
    to: disarmed
actions:
  - action: weather.get_forecasts
    target:
      entity_id: weather.buienradar
    data:
      type: daily
    response_variable: weer
  - variables:
      wie: "{{ trigger.to_state.attributes.changed_by }}"
      dag: "{{ weer['weather.buienradar'].forecast[0] }}"
      weer_tekst: >-
        nu {{ state_attr('weather.buienradar', 'temperature') | round(0) | int }} graden,
        vandaag tussen {{ dag.templow | round(0) | int }} en {{ dag.temperature | round(0) | int }} graden
  - action: trinity.vraag
    data:
      tablet: <apparaat-id van de tablet>
      tekst: >-
        {{ wie }} heeft net het alarm uitgeschakeld. Begroet {{ wie }} kort.
        Gebruik alleen deze gegevens en verzin geen andere getallen. Weer: {{ weer_tekst }}.
      reserve_tekst: "Hallo {{ wie }}. Het is {{ weer_tekst }}."
```

## Assistent: antwoord op een speaker

In Trinity (Specifiek › Assistent › Antwoord afspelen op) kies je waar het antwoord klinkt: op de tablet, op een vaste speaker, of op de speaker in dezelfde ruimte als de tablet. De vraag gaat altijd via de microfoon van de tablet; een speaker kan geen microfoon zijn.

- De ruimte is die van het apparaat van de tablet in HA. Een speaker (`media_player`) telt mee als hij zelf, of anders zijn apparaat, in dezelfde ruimte staat. Google Cast gaat voor.
- Trinity speelt het gesproken antwoord van de assistent af op de speaker (`media_player.play_media`). Je hoort dus dezelfde stem als op de tablet.
- Het antwoord komt 1 tot 3 seconden later, vaak met een startgeluidje. Muziek op die speaker stopt. Bij een wedervraag luistert de tablet pas weer als de speaker klaar is.
- Lukt het niet (geen speaker in de ruimte, of hij is onbereikbaar), dan klinkt het antwoord op de tablet.

## Rollen

De tablet (of telefoon) heeft in Trinity een rol. Alleen een **wandpaneel** wordt vanuit HA bediend op scherm en pagina's. Bij **Achtergrond** (bijvoorbeeld een oude telefoon als camera) en **Smartspeaker** laat Trinity het scherm met rust; de entities Scherm, Wekken bij beweging, Helderheid en Pagina zijn dan niet beschikbaar. Camera, beweging, stream, batterij en de update-entity werken gewoon.

## Updates van de app

De Trinity-app staat in een privé-repo. Om nieuwe versies op te halen heeft Home Assistant een GitHub-token nodig:

1. Maak op github.com een **fine-grained token** (Settings › Developer settings › Personal access tokens › Fine-grained tokens), alleen voor de repo `rsatoer/trinity-app`, met de rechten **Contents: Read-only**.
2. Ga in HA naar Instellingen › Apparaten en diensten › Trinity › ⚙ (opties) en plak het token.

Daarna kijkt HA elke zes uur of er een nieuwe uitgave is. Elke tablet krijgt een update-entity **Trinity-app**. Installeren haalt de APK één keer op in HA (map `trinity` in de configuratie) en stuurt de tablet een opdracht. De tablet downloadt de APK bij HA met zijn eigen inlog, controleert de SHA-256 en installeert hem. Het token gaat nooit naar een tablet.

De eerste keer vraagt Android op de tablet om bevestiging; daarna (Android 12 en nieuwer) meestal niet meer.

## Ontkoppelen

Verwijder de koppeling van de tablet in Home Assistant. De tablet krijgt dan een nieuwe code en verschijnt weer bij Ontdekt.

## Ontwikkelen

GitHub Actions controleert elke wijziging met:

- hassfest: de regels van Home Assistant
- de HACS-controle
- tests met een echte Home Assistant: koppelen, staat, opdrachten, camera en ontkoppelen

De tests draai je zelf met:

```bash
pip install -r requirements_test.txt
pytest
```
