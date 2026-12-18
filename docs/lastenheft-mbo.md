# Lastenheft MBO (Mailbox.org → Home Assistant)

> Stand 18.12.2026 · Status: **Freigegeben (Benni, 18.12.2026)** · Umsetzung: [#2](https://github.com/levtos/mbo/issues/2) · Projektname **MBO**, Repo `Levtos/mbo`, Domain `mbo` · Review: [#1](https://github.com/Levtos/mbo/issues/1)
> Prisma-Bezug: [ADR 0013](https://github.com/Levtos/prisma/blob/main/docs/adr/0013-calendar-cache.md) (Kalender als Quelle, Cache, Gültigkeit, Unknown), Lastenheft Somnus §4 (Musterliste Urlaub/Krank, prisma#286)

## 1. Einordnung und Ziel

MBO ist eine schmale, eigenständige Home-Assistant-Integration. Sie holt Daten bei Mailbox.org ab und stellt sie in Home Assistant bereit. Sie enthält **keine Fachlogik**. In Version 1 geht es nur um Kalender.

Ziel: Prisma bekommt zuverlässig die Termine aus Bennis Mailbox.org-Kalendern, ohne die bisherigen Ausfälle und Warnungen der CalDAV-/ICS-Einbindung von Home Assistant.

Grundregel (Benni, 17.12.2026): Traber ist die einzige Brücke zwischen Home Assistant und Prisma bzw. Kaleido. Kleine Datenquellen-Integrationen ohne Fachlogik sind erlaubt, so wie der Title Resolver. MBO ist so eine Datenquelle.

## 2. Bestätigte Entscheidungen

| Nr. | Entscheidung |
|---|---|
| B1 | MBO ist die Schnittstelle zwischen Mailbox.org und Home Assistant. |
| B2 | Version 1 umfasst ausschließlich Kalender. |
| B3 | Die fachliche Auswertung (Urlaub, krank, Arbeitstag, Termin heute) bleibt in Prisma. MBO liefert die vollständige Terminliste je Kalender, keine vorgefilterten Ja/Nein-Entitäten (Benni, 17.12.2026). |
| B4 | Bestehende Prisma-Funktionen werden nicht dupliziert (Musterliste, Tagesart, Abdeckungsprüfung, Gültigkeit). |
| B5 | MBO stellt Standard-Kalenderentitäten von Home Assistant bereit. Prisma liest sie unverändert über den bestehenden Adapter `ha_calendar` (`calendar.get_events`). |
| B6 | Stabilität, Datenqualität und selbst steuerbare Fehlerbehandlung haben Vorrang. |
| B7 | Die Architektur lässt spätere Erweiterungen zu (Kapitel 11), ohne Neueinrichtung. |
| B8 | Version 1 arbeitet ausschließlich lesend (Kapitel 8). |

## 3. Ausgangslage

- Bei Mailbox.org gibt es vier Kalender: Schulferien NRW, Privat, Geburtstage, Feiertage.
- Heute liefern `calendar.kalender`, `calendar.feiertage` und `calendar.geburtstage` die Termine. Sie haben keinen Eintrag in der Entity-Registry; vermutlich stammen sie aus einer CalDAV-Einbindung per YAML (nicht geprüft).
- Bekannte Fehler laut Bennis Beobachtungen:
  - HTTP 404 und 503,
  - wiederkehrende ICS-Kompatibilitätswarnungen wegen überflüssiger Leerzeichen, interner Warnungszähler zuletzt bei 64,
  - private Termininhalte im Home-Assistant-Protokoll.

## 4. Kompatibilität mit Prisma (ADR 0013)

Geprüft gegen ADR 0013 und den Prisma-Code (`calendar_cache.py`, `calendar_coverage.py`).

| Nr. | Anforderung an MBO | Grund in Prisma |
|---|---|---|
| K1 | `calendar.get_events` liefert je Termin `summary`, `start`, `end`, optional `location`. Ganztägige Termine als Datum (`YYYY-MM-DD`), Termine mit Uhrzeit mit Zeitzone. Das Ende ist exklusiv. Mehrtägige Termine bleiben ein Termin. | Prisma normalisiert genau diese Felder und erkennt „ganztägig“ an der Datumsform. Ende ≤ Beginn oder gemischte Formen sind für Prisma ein Fehler. |
| K2 | **Keine künstliche Frische, eine feste Gesamtschranke.** MBO beantwortet Abfragen aus dem eigenen Zwischenspeicher nur, solange der letzte erfolgreiche Serverabruf jünger ist als die MBO-Gültigkeit (A1). Danach antwortet MBO mit einem Fehler, nie mit einer leeren Liste und nie mit alten Daten. Details in 4.1. | Für Prisma belegt eine erfolgreiche Abfrage den aktuellen Datenbestand. Mit dem Fehler behält Prisma seinen eigenen Bestand bis `expires_at` und geht danach auf `unknown/input_stale`. |
| K3 | **Außerhalb des abgerufenen Zeitraums keine leere Liste.** Fragt Prisma einen Zeitraum ab, den MBO nicht abgerufen hat, antwortet MBO mit einem Fehler. | Die Abdeckungsprüfung für Feiertage und Schulferien fragt bis zu 24 Monate voraus. Eine leere Liste hieße dort „sicher keine Termine“. |
| K4 | **Leer ist nicht fehlend.** Ein erfolgreicher Abruf ohne Termine ergibt eine gültige leere Liste. | ADR 0013: Fehlende Antwort ≠ leere Liste. |
| K5 | Gleiche Termine bleiben erhalten. MBO fasst nie nach Titel zusammen. Echte Doppelungen aus derselben Serverantwort (gleiche UID und RECURRENCE-ID) werden einmal geliefert. | ADR 0013: Termine sind eine Multimenge. |
| K6 | MBO kürzt keine Liste unbemerkt. | Prisma begrenzt auf 1.000 Termine und 1 MiB je 31-Tage-Fenster und meldet Überschreitung als Fehler. |
| K7 | Keine privaten Termininhalte in allgemeinen Protokollen oder HA-Problemmeldungen. | ADR 0013, gleiche Regel. |
| K8 | **Nur vollständige Listen.** Eine Antwort ist entweder vollständig oder ein Fehler. MBO liefert nie eine Liste, aus der ein Termin herausgefallen ist. | Fehlt ausgerechnet der Urlaubstermin, würde Prisma „kein Urlaub“ annehmen. Wahrheit hat Vorfahrt vor Verfügbarkeit (Prisma ADR 0034). |

### 4.1 Gültigkeit von Anfang bis Ende (K2, Review R01)

Prisma vergibt bei jeder erfolgreichen Abfrage eine eigene Frist (`max_age_s`, Vorschlag 1 h). Liefert MBO aus dem Zwischenspeicher, verlängert sich Prismas Frist dadurch, aber **nie über die MBO-Frist hinaus plus Prismas eigene Frist**:

- MBO-Frist endet um `letzter erfolgreicher Serverabruf + A1`. Ab dann antwortet MBO mit Fehler `stale`.
- Prisma hält danach seinen Bestand höchstens noch `max_age_s` und meldet dann `unknown/input_stale`.
- **Gesamtschranke:** Die Termine, mit denen Prisma rechnet, sind höchstens `A1 + max_age_s` alt. Mit der Standardkonfiguration (A1 = 24 h, `max_age_s` = 3600) sind das 25 h; bei individuell geänderter Gültigkeit gilt die Summe `A1 + max_age_s`. Es gibt keine endlose Verlängerung. Verbindlich (A1): In der Prisma-Verknüpfung ist `max_age_s` höchstens 3600.

Das geht ohne Änderung am Prisma-Adapter. Damit die echte Datenlage sichtbar bleibt, zeigt MBO je Kalender „Zuletzt erfolgreich vom Server gelesen“ und „Gültig bis“ (F7). Ein Zwischenspeicher-Treffer setzt keinen dieser Zeitpunkte neu.

Verworfene Alternative: Prisma liest den Serverzeitpunkt aus einem Attribut von MBO und rechnet seine Frist ab dort. Das wäre genauer, braucht aber eine Prisma-Änderung am Adapter. Nur bei konkretem Bedarf (E+7).

## 5. Funktionale Anforderungen V1

**F1 Einrichtung.** Einrichtung über die Oberfläche (Config Flow) mit Mailbox.org-Adresse und Passwort. Empfohlen wird ein Anwendungspasswort nur für CalDAV. Der Server ist fest `https://dav.mailbox.org`. Die Verbindung wird vor dem Speichern geprüft.

**F2 Kalender finden und auswählen.** MBO findet alle Kalender des Kontos automatisch. Benni wählt aus, welche abonniert werden. Die Auswahl ist später in den Optionen änderbar. Neue oder gelöschte Kalender auf dem Server werden erkannt und angezeigt, aber nicht ungefragt abonniert.

**F3 Eine Entität je Kalender.** Für jeden ausgewählten Kalender gibt es eine Kalenderentität `calendar.mbo_<kalender>`. Der Name ist änderbar, die ID bleibt stabil (Server-Kennung des Kalenders als `unique_id`).

**F4 Termine.** Unterstützt werden ganztägige, mehrtägige und wiederkehrende Termine (RRULE, RDATE, EXDATE, geänderte Einzeltermine über RECURRENCE-ID). Zeitzonen kommen aus VTIMEZONE bzw. der Kalenderzeitzone. Sommer- und Winterzeit, Jahreswechsel und 23-/25-Stunden-Tage werden korrekt behandelt.

**F5 Abrufzeitraum.** Einstellbar je Kalender, Standard **1 Monat zurück und 25 Monate voraus**. Damit deckt MBO den 31-Tage-Weckplan und die längste mögliche Abdeckungsprüfung von Prisma (24 Monate) ab, ohne dass etwas nachträglich erweitert werden muss. Die Datenmenge bleibt klein. Ein kürzerer Zeitraum ist möglich; Abfragen außerhalb ergeben dann `out_of_range` (K3). Review R03: statt einer dynamischen Erweiterung ein ausreichend großer Standard, weil das einfacher und besser prüfbar ist.

**F6 Abrufintervall und Gültigkeit.** Einstellbar je Kalender: „Neu lesen alle“ (Standard 15 min) und „Ohne neuen Abruf gültig für“ (Standard: Entscheidung A1). Zusätzlich gibt es einen Knopf „Jetzt neu lesen“. Abrufe für denselben Kalender werden gebündelt, kein sekündlicher Abruf.

**F7 Status und Diagnose.** Je Kalender gibt es einen Diagnose-Sensor mit Zustand (siehe Kapitel 6), „Zuletzt erfolgreich gelesen“, „Gültig bis“, „Abgedeckt bis“, Anzahl der Termine im Zeitraum, letztem Fehlergrund als festem Code und Warnungszähler. Dazu kommt je Konto ein Verbindungssensor. Der Diagnose-Download zeigt keine Termintexte und keine Zugangsdaten.

**F8 Neu anmelden.** Abgelaufene oder falsche Zugangsdaten starten den Home-Assistant-Ablauf „Neu authentifizieren“. Es gibt keine Wiederholungsschleife gegen den Server.

**F9 Neustart.** Nach einem Neustart von Home Assistant lädt MBO den letzten Bestand mit seinen unveränderten Fristen. Ein abgelaufener Bestand wird dadurch nicht wieder frisch. Danach folgt sofort ein Abruf.

**F10 Entfernen.** Wird ein einzelner Kalender abgewählt, werden nur seine Entitäten und sein Zwischenspeicher gelöscht; Konto und Zugangsdaten bleiben. Erst beim Entfernen des ganzen Kontos werden auch die Zugangsdaten gelöscht.

**F11 Diagnose mit Termininhalten.** Ein eigener Schalter „Termininhalte im Diagnoseprotokoll zeigen“, standardmäßig aus, schaltet sich nach 60 min selbst ab. Nur dann erscheinen Titel und Orte, auch auf DEBUG. Zugangsdaten erscheinen nie.

## 6. Datenqualität: Zustände je Kalender

| Zustand | Bedeutung | Antwort auf `get_events` |
|---|---|---|
| `aktuell` | Letzter Abruf erfolgreich und innerhalb der Gültigkeit | Termine im Zeitraum, gegebenenfalls leere Liste |
| `leer` | Wie aktuell, der Kalender hat im Zeitraum keine Termine | leere Liste (gültig) |
| `aktuell, letzter Abruf gestört` | Der letzte Abruf ist fehlgeschlagen, der vorige erfolgreiche Stand ist aber noch gültig (Review R07) | Termine aus dem gültigen Stand; Fehlercode und Zeitpunkt des Fehlers im Diagnose-Sensor |
| `veraltet` | Es gab einen erfolgreichen Abruf, aber er ist älter als die Gültigkeit | Fehler `stale` |
| `nicht verfügbar` | Noch nie erfolgreich gelesen, Zugangsdaten ungültig, oder der Kalender existiert auf dem Server nicht mehr | Fehler; die Entität ist `unavailable` |
| außerhalb des Zeitraums | Die Abfrage liegt außerhalb des abgerufenen Zeitraums | Fehler `out_of_range` |

Zwischenspeicher-Treffer verlängern nie die Gültigkeit. Nur ein erfolgreicher Serverabruf setzt „Zuletzt erfolgreich gelesen“ neu.

## 7. Fehlerbehandlung

| Fall | Verhalten |
|---|---|
| 401, oder 403 bei der Anmeldung bzw. Kontoabfrage | Abrufe für das Konto stoppen, Neu-Authentifizierung (F8), einmalige Problemmeldung. |
| 403 für einen einzelnen Kalender | Nur dieser Kalender wird `nicht verfügbar`, die anderen laufen weiter (Review R04). Reparaturhinweis. |
| 404 für einen Kalender | Nur dieser Kalender wird `nicht verfügbar`. Kalenderliste neu erkennen. Ändert sich nur die Adresse, wird automatisch neu zugeordnet; sonst Reparaturhinweis. |
| 429 / 503 | `Retry-After` beachten. Sonst wiederholen nach 5, 30 und 120 s, danach normaler Takt. Der alte Bestand gilt bis zum Ablauf weiter. |
| Andere 5xx, Zeitüberschreitung, Netzfehler | Wie 503, mit eigenem Fehlercode. |
| TLS-/Zertifikatsfehler | Wie 503, mit eigenem Fehlercode. Die Zertifikatsprüfung ist immer an; es gibt keine Option, sie abzuschalten (Review R09). |
| ICS: harmlose Formfehler (überflüssige Leerzeichen, Zeilenumbrüche, Groß-/Kleinschreibung) | Nach festen, getesteten Regeln normalisieren. Der Termin ist danach vollständig lesbar. Im Warnungszähler zählen, nicht einzeln protokollieren. |
| ICS: ein Termin bleibt auch nach der Normalisierung unlesbar | **Der ganze Abruf dieses Kalenders gilt als fehlgeschlagen** (Code `event_unreadable`, K8). Kein Teilstand wird veröffentlicht. Der vorige vollständige Stand gilt bis zum Ablauf (Zustand `aktuell, letzter Abruf gestört`), danach `veraltet`. Der Diagnose-Sensor nennt UID und Datum des betroffenen Termins (ohne Titel), damit Benni ihn bei Mailbox.org reparieren kann (Review R02). |
| ICS: der ganze Kalender ist unlesbar | Abruf fehlgeschlagen, alter Bestand gilt bis zum Ablauf. |

**Protokoll-Regeln:** Gleiche Fehlermeldungen werden zusammengefasst: einmal melden, danach nur ein Zähler und höchstens alle 60 min eine Zusammenfassung. Ausnahme Wiederholungen: Fehler, die noch wiederholt werden (5, 30 und 120 s), stehen nur auf DEBUG, eine Warnung kommt erst, wenn der Fehler nach dem dritten Wiederholversuch weiter besteht. Nach dem ersten Erfolg kommt eine Entwarnung, aber nur, wenn vorher eine Warnung ausgegeben wurde. In allen Protokollstufen, auch DEBUG, stehen nur Kalendername, Fehlercode, HTTP-Status, UID und Anzahl, nie Titel, Orte, Beschreibungen, Teilnehmer oder Zugangsdaten. Termininhalte nur mit dem Diagnoseschalter aus F11 (Review R05).

## 8. Nur lesend und Sicherheit

- MBO verwendet ausschließlich lesende Anfragen (PROPFIND, REPORT, GET). Ein Test stellt sicher, dass keine schreibende Methode (PUT, POST, DELETE, MOVE, PROPPATCH, MKCALENDAR) im Code vorkommt oder abgesetzt werden kann.
- Die Home-Assistant-Funktionen zum Anlegen, Ändern und Löschen von Terminen werden nicht angeboten.
- Empfehlung: ein Mailbox.org-Anwendungspasswort nur für CalDAV, nicht das Hauptpasswort. Lesend erzwingt MBO selbst, nicht das Passwort.
- Zugangsdaten liegen nur im Config Entry und werden in Diagnose und Protokoll redigiert.

## 9. Nicht-funktionale Anforderungen

- Home Assistant darf durch MBO nie instabil werden: alles asynchron, kein blockierendes I/O im Event-Loop, feste Zeitlimits, Parser-Arbeit außerhalb des Event-Loops, begrenzte Antwortgrößen.
- Keine Abhängigkeit von den Home-Assistant-Integrationen `caldav` oder `ics`.
- Code und Kennungen auf Englisch, Oberfläche auf Deutsch in Du-Form und leichter Sprache.
- Installation über HACS. Releases mit CHANGELOG-Eintrag. CI mit Tests und Lint.
- Alle Einstellungen sind in der Oberfläche änderbar (G3), ohne YAML.

## 10. Technische Empfehlungen (Entscheidung durch Claude/Codex, keine Freigabe nötig)

| Nr. | Empfehlung |
|---|---|
| T1 | Eigener schlanker CalDAV-Client mit der `aiohttp`-Sitzung von Home Assistant (Discovery: `current-user-principal` → `calendar-home-set` → Kalender). Bibliotheken nur zum Einlesen: `icalendar`, `recurring-ical-events`. Codex prüft im Design, ob `caldav` als Bibliothek Vorteile bringt; maßgeblich ist volle Kontrolle über Fehler und Protokoll. |
| T2 | Wiederholungen werden in MBO aufgelöst (clientseitig), nicht mit Server-`expand`. Das ist unabhängig vom Serververhalten und gut testbar. |
| T3 | Abruf per `calendar-query` mit Zeitbereich. Wenn der Server es unterstützt, `getctag`/`sync-token` als schneller Vorab-Check „nichts geändert“. Ein unveränderter Stand zählt als erfolgreicher Abruf, weil der Server ihn bestätigt hat. **Ein unveränderter `getctag`/`sync-token` bestätigt ausschließlich den bereits abgerufenen Zeitraum.** Wird die zeitliche Abdeckung erweitert (größerer Zeitraum, Tageswechsel verschiebt das Fenster), ist für den neuen Teil ein tatsächlicher Serverabruf nötig. |
| T4 | Ein Koordinator je Konto, Kalender als Unterobjekte. Spätere Dienste (Mail, Kontakte) kommen als eigene Module unter demselben Konto dazu (Kapitel 11). |
| T5 | Zwischenspeicher über den Store von Home Assistant, atomar geschrieben, mit Abrufzeit und Gültigkeit je Kalender. |
| T6 | Synthetische Testdaten (ICS-Fixtures) für alle Fälle aus Kapitel 12. Keine echten Termine im Repo. |

## 11. Perspektivische Erweiterungen (nicht Teil von V1)

| Nr. | Erweiterung | Vorbereitung in V1 |
|---|---|---|
| E1 | E-Mail-Empfang und Ereignisse bei neuen Nachrichten (IMAP) | Konto-Koordinator (T4); Anwendungspasswort je Dienst einplanbar |
| E2 | E-Mail-Versand (SMTP), z. B. als `notify` | wie E1 |
| E3 | Kontakte und Adressbücher (CardDAV) | Discovery-Code aus T1 wiederverwendbar |
| E4 | Aufgaben und Erinnerungen (VTODO) | ICS-Parser aus T1 wiederverwendbar |
| E5 | Anbindung einer künftigen Benachrichtigungslösung (z. B. Kaleido-Benachrichtigungsmodul) | keine; Entscheidung später |
| E6 | Nextcloud als Ausweichquelle (Benni testet die Synchronisation Mailbox.org ↔ Nextcloud). Ob und wie Prisma zwischen Quellen wählt, wird erst nach erfolgreichem Test entschieden. Kein Bestandteil und kein Blocker von V1. | Die Gültigkeits- und Zustandsregeln aus Kapitel 4 und 6 gelten quellenunabhängig. |

## 12. Abnahme V1

- Tests mit synthetischen Daten für: Discovery, Auswahl, ganztägig, mehrtägig, wiederkehrend mit Ausnahmen und geänderten Einzelterminen, DST, Jahreswechsel, exklusives Ende, leerer Kalender, Kalender gelöscht (404), 401, 403 für Konto und für einen einzelnen Kalender, 429 mit `Retry-After`, 503 mit Backoff, Zeitüberschreitung, TLS-Fehler ohne Abschaltmöglichkeit, ICS mit überflüssigen Leerzeichen, ein unlesbarer Termin (ganzer Abruf fehlgeschlagen, voriger Stand bleibt), ganz kaputter Kalender, Zustand `aktuell, letzter Abruf gestört`, Neustart mit gültigem und mit abgelaufenem Bestand, Abfrage außerhalb des Zeitraums, Abwählen eines Kalenders ohne Verlust der Zugangsdaten, „nur lesend“ (Kapitel 8), keine Termininhalte im Protokoll auf allen Stufen ohne Diagnoseschalter (Log-Prüfung im Test).
- **Kombinierte Gültigkeit (Review R10):** simulierte Uhr mit letztem Serverabruf, wiederholten Zwischenspeicher-Antworten und einer nachgebildeten Prisma-Frist (`max_age_s`). Nachweis: Ab `letzter Serverabruf + A1` antwortet MBO mit `stale`; die nachgebildete Prisma-Frist endet spätestens `A1 + max_age_s` nach dem letzten Serverabruf; Zwischenspeicher-Treffer verschieben „Zuletzt erfolgreich gelesen“ nicht.
- Kompatibilitätstest: Die Antwort von `calendar.get_events` wird mit der Normalisierung aus Prisma (`normalize_events`) geprüft. Grundlage ist eine Kopie der Regeln als Testfixture, kein Import aus Prisma.
- Live-Abnahme durch Benni: alle vier Kalender eingerichtet, Prisma-Verknüpfungen umgehängt, 48 h ohne Warnungsflut, Abdeckung für Feiertage und Schulferien bestätigt.

## 13. Abgrenzung

- Nicht in MBO: Urlaub/krank/Arbeitstag/Termin-heute, Musterliste, Tagesart, Abdeckungsprüfung. Das bleibt in Prisma.
- Der Prisma-Teil (Menüpunkt „Mailbox › Kalender“: Kalender zuordnen, Zustand und Abdeckung anzeigen, Musterliste pflegen) gehört in den Prisma-Auftrag, nicht in dieses Repo.
- Keine Schreibfunktionen, kein Mail, keine Kontakte in V1.

## 14. Entscheidungen

**A1 – Gültigkeit bei Ausfall von Mailbox.org** · *entschieden (Benni, 18.12.2026)*: **24 h als Standard**, je Kalender in der Oberfläche änderbar. In der Prisma-Verknüpfung ist `max_age_s` höchstens 3600 (1 h). Gesamtschranke in der Standardkonfiguration höchstens 25 h; bei individuell geänderter Gültigkeit `A1 + max_age_s` (4.1).

**A2 – Projektname und Repo.** · *entschieden (Benni, 18.12.2026)*: MBO, Repo `Levtos/mbo`, Domain `mbo`.

**A3 – Umstieg** · *entschieden (Benni, 18.12.2026)*: MBO zusätzlich einrichten, Prisma-Verknüpfungen auf `calendar.mbo_*` umhängen (`max_age_s` ≤ 3600). Die alte CalDAV-/ICS-Einbindung bleibt **48 h** zum kontrollierten Vergleich aktiv und wird erst nach erfolgreicher Prüfung und **Freigabe durch Benni** entfernt. Kein dauerhafter Parallelbetrieb.

## 15. Hinweise ohne Auswirkung auf den Code

- **Geburtstage (Review R08):** Laut Mailbox.org ist der eingebaute Geburtstagskalender virtuell und lässt sich nicht per CalDAV abrufen. Da heute `calendar.geburtstage` in Home Assistant existiert, handelt es sich vermutlich um einen eigenen, normalen Kalender (nicht geprüft). MBO zeigt bei der Einrichtung nur Kalender, die der Server liefert. Fehlt „Geburtstage“ dort, ist es der virtuelle Kalender.

## 16. Umsetzungsplan für Codex (nach Freigabe)

Ein Auftrag, eine Beta `0.1.0b1`, Größe **groß** (neue Integration). Ablauf nach `Levtos/control` `docs/workflow/working-rules.md`: Design-PR → Claude-Review → Go → Arbeitspakete nacheinander bauen → Claude-Review → Release (für Betas gilt das Go als erteilt) → Live-Abnahme durch Benni. Während des Baus keine Testläufe, getestet wird nach AP5.

| Issue | Inhalt | Abhängig von |
|---|---|---|
| Auftrag | MBO 0.1.0b1: Design-PR, Steuerung der Arbeitspakete, Release, CHANGELOG, Anleitung für Einrichtung und Umstieg (A3) | Freigabe dieses Lastenhefts |
| AP1 | Grundgerüst: Struktur, `manifest.json`, HACS, CI (Tests, Lint, Format, Typen), Test-Fixtures (T6) | Design-Go |
| AP2 | CalDAV-Client, Anmeldung, Discovery, Kalenderauswahl, Optionen, Neu-Authentifizierung, Entfernen, nur lesend (F1, F2, F8, F10, Kapitel 8, T1) | AP1 |
| AP3 | Abruf und ICS: Zeitraum, Wiederholungen, Normalisierung, Vollständigkeit, Zwischenspeicher, Neustart (F4–F6, F9, K5, K6, K8, T2, T3, T5) | AP2 |
| AP4 | Kalenderentitäten, `get_events`, Zustände, Gültigkeit von Anfang bis Ende (F3, K1–K4, Kapitel 6, 4.1) | AP3 |
| AP5 | Fehlerbehandlung, Protokoll, Diagnose-Sensoren, Diagnoseschalter (Kapitel 7, F7, F11, K7) | AP4 |

Jedes Arbeitspaket-Issue enthält Ziel, Ausgangslage, Umfang, „Fertig, wenn …“, Größe und die Pflichttests aus Kapitel 12, die zu ihm gehören. Die Abnahme der Beta umfasst alle Tests aus Kapitel 12.
