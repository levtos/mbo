# MBO 0.1.0b1 – Entwurf für das Design-Review

[Auftrag #2](https://github.com/Levtos/mbo/issues/2) · [Lastenheft](https://github.com/Levtos/mbo/blob/main/docs/lastenheft-mbo.md) · [Prisma ADR 0013](https://github.com/Levtos/prisma/blob/main/docs/adr/0013-calendar-cache.md)

Auf main liegt bisher nur das freigegebene Lastenheft. MBO soll je ausgewähltem Kalender einen vollständigen, befristet gültigen Stand über die HA-Kalenderschnittstelle liefern. Ein Fehler darf nie wie ein erfolgreich gelesener leerer Kalender aussehen. Fachlogik und Prisma bleiben unverändert.

## Aufbau unter custom_components/mbo

| Modul | Verantwortung |
|---|---|
| `__init__.py`, coordinator.py | Ein Konto je Config Entry, ein Koordinator je Konto. Je Kalender eigene Fristen, Sperre, laufender Task und Fehlerzustand. Beim Entladen Timer und Tasks abbrechen und abwarten. |
| config_flow.py | Anmeldung vor Speichern prüfen, Kalender auswählen, Optionen je Kalender bearbeiten, Neu-Anmeldung für dasselbe Konto. Deutsch in Du-Form und Englisch. |
| dav.py | Discovery, Token-Prüfung und Zeitbereichsabfrage. Nur typisierte Ergebnisse und bereinigte Fehler über die Modulgrenze geben. |
| parsing.py, models.py | DAV-Antwort und ICS prüfen, Serien auflösen, unveränderlichen Kandidaten erzeugen. |
| store.py | Versionierte HA-Stores je Entry und Kalender, atomarer Austausch, Wiederherstellung und Löschung. |
| calendar.py, button.py | CalendarEntity ohne Schreibfunktionen, lokaler Bereichsfilter und „Jetzt neu lesen“. |
| sensor.py, switch.py, diagnostics.py, errors.py | Verbindungs- und Kalenderzustand, Diagnosefreigabe, Download, Fehlercodes, Reparaturhinweise und Meldungszähler. |

### Transport und Identität

Die Bibliothek caldav würde Discovery und DAV-Objekte bereitstellen. Für drei Leseoperationen überwiegt der Aufwand, ihre Methoden, Fehlertexte, Weiterleitungen und Wiederholungen zusätzlich zu kontrollieren. Daher nutzt dav.py die aiohttp-Sitzung von HA mit fester Basis https://dav.mailbox.org, aktiver Zertifikatsprüfung und ohne automatische Redirects. Nur PROPFIND, REPORT und GET sind aufrufbar. Vor jeder Anfrage aufgelöste Ziele auf gleiche HTTPS-Origin ohne eingebettete Zugangsdaten prüfen. Anmeldedaten bleiben ausschließlich im Config Entry. Die Einrichtung empfiehlt ein Anwendungspasswort nur für CalDAV.

D2 erlaubt 301, 302, 307 und 308 nur innerhalb derselben HTTPS-Origin ohne Zugangsdaten. Methode und Body bleiben für maximal drei manuelle Sprünge erhalten. Ein unsicheres Ziel oder ein vierter Sprung führt vor einer weiteren Anfrage zu `network_error`.

PROPFIND ermittelt current-user-principal, dann calendar-home-set und dessen Kalender mit VEVENT-Unterstützung. Bei Einrichtung, in den Optionen und nach 404 neu ermitteln. Neue und fehlende Kalender anzeigen, nur explizite Auswahl übernehmen. Registry-ID aus Konto-Namensraum und stabiler Serverkennung bilden, HA schlägt `calendar.mbo_<kalender>` vor. Anzeigename und aktuelle Adresse separat halten. Bei fehlender dauerhafter Kennung die kanonische Ressourcenadresse als Ersatzkennung verwenden. Bei Adresswechsel nur mit eindeutig gleicher dauerhafter Kennung automatisch zuordnen. Sonst Reparatur anbieten. Gleiche Namen reichen nie als Beleg.

Abwahl sperrt den Kalender, verwirft ausstehende Ergebnisse per Generationsnummer, beendet Tasks und entfernt dessen Entitäten und Store. Andere Kalender und Zugangsdaten bleiben erhalten. Erst das Entfernen des Kontos löscht alle zugehörigen Stores und den Entry. Einfaches Entladen erhält die Daten.

## Vom Server zum veröffentlichten Stand

1. Lokale Tagesgrenzen in der Kalenderzone bilden, standardmäßig einen Kalendermonat zurück und 25 voraus, am Monatsende auf den letzten gültigen Tag begrenzen. Grenzen für REPORT in UTC umrechnen. Alle Intervalle sind rechts offen. Takt je Kalender 15 Minuten, A1 standardmäßig 24 Stunden, beides und Fenster in den Optionen änderbar.
2. Timer, manueller Abruf und Start teilen pro Kalender einen laufenden Task. Vorschlag für die erste Beta sind höchstens zwei gleichzeitige Anfragen pro Konto, 30 Sekunden Gesamtzeit pro Anfrage und 16 MiB dekomprimiert je Antwort. Gestreamt zählen. Bei Überschreitung komplett verwerfen. XML ohne DTD oder externe Entitäten verarbeiten. Parsing außerhalb des Event-Loops mit begrenzter Parallelität und begrenzter Expansion. Ein Timeout gibt keinen weiteren Parserplatz frei, solange der Worker läuft.
3. Nur eine erfolgreiche Serverprüfung mit identischem Token derselben Ressource und Tokenart darf einen vorhandenen vollständigen Stand erneut bestätigen. Voraussetzung ist, dass das gesamte Sollfenster bereits enthalten ist. Bei Erweiterung, Tagesverschiebung über eine Grenze, geändertem oder fehlendem Token den gesamten Zielbereich per calendar-query lesen. Token vor und nach REPORT vergleichen und nur bei Übereinstimmung an den Stand binden. Bei Wechsel während des Lesens den Kandidaten verwerfen. Ohne Token bleibt REPORT maßgeblich.
4. Alle DAV-Teilstatus und erforderlichen calendar-data prüfen. Fehlende Ressourceninhalte, Abbruch, Serverkürzung oder unvollständiges XML sind Fehler. Nur eine vollständig gültige Antwort ohne Treffer belegt Leere.
5. Zeilenenden vereinheitlichen und Faltungen auflösen. Nur syntaktischen Leerraum an Feldnamen und Trennzeichen korrigieren, Namen und Schlüsselwörter kanonisieren. Textwerte und UID unverändert lassen. Korrekturen zählen. Mit fest versionierten icalendar und recurring-ical-events alle VEVENTs einschließlich Parserfehlern prüfen. VTIMEZONE berücksichtigen, lokale Zeiten in der Kalenderzone interpretieren. RRULE und RDATE mit EXDATE und RECURRENCE-ID einschließlich verschobener Ausnahmen clientseitig auflösen. Originalen Instanzbeginn als Schlüssel für erzeugte Vorkommen behalten. Identische UID und Instanz nur einmal übernehmen, widersprüchliche Varianten als Fehler behandeln. Gleiche Titel mit verschiedener Identität bleiben erhalten.
6. Ende nach Beginn und einheitliche Zeitform prüfen. Ganztägige Daten als Datum belassen, lokale Mitternächte einzeln umrechnen. Mehrtägige Termine bleiben ganz. Nur Überschneidungen mit Beginn vor Fensterende und Ende nach Fensterbeginn aufnehmen. Jede unlesbare Komponente verwirft den gesamten Kandidaten dieses Kalenders.

### Persistenz und Konkurrenz

| Feld im Store v1 | Inhalt |
|---|---|
| entry_id, calendar_key, schema_version | Bindung an Konto, Kalender und lesbares Format |
| covered_from, covered_until, timezone | Tatsächlich belegter Bereich und Kalenderzone |
| server_read_at, valid_until | UTC-Zeit der erfolgreichen Serverantwort und absolute Ablaufzeit |
| token_kind, token | Optionale Bestätigung genau dieses Bestands |
| events | Vollständige Liste mit uid, recurrence_id, summary, start, end, optional location und Datumsart |
| blocked_reason, last_error, error_at, warning_count | Zugriffssperre und Diagnose getrennt vom Erfolg, bei Lesefehler soweit ermittelbar UID und Datum |

Unter der Kalendersperre Generation erneut prüfen, den vollständigen Kandidaten atomar speichern und erst danach die Referenz für alle Leser austauschen. Bei Schreibfehler bleibt der letzte Stand mit der alten Frist maßgeblich. Fehler ändern nur Metadaten. Eine Zugriffssperre hat sofort Vorrang und muss Neustarts überstehen. Bei nicht speicherbarer Sperre den alten Store für die Wiederherstellung ausschließen. Nach Neustart Bindung, Format und Fristen prüfen, defekte Daten verwerfen und sofort neu abrufen, sofern keine Anmeldesperre besteht. Eine kürzere A1 begrenzt die alte Frist sofort. Eine längere A1 greift erst nach Serverbestätigung.

## Zustände und Antwort in Prioritätsreihenfolge

| Bedingung | Diagnose | calendar.get_events |
|---|---|---|
| Zugriff gesperrt, Ressource fehlt oder noch kein Erfolg | nicht verfügbar | Entität unavailable, Fehler |
| Jetzt mindestens valid_until | veraltet | Fehler stale |
| Gültig, aber Anfrage nicht vollständig abgedeckt | Zustand bleibt erhalten | Fehler out_of_range |
| Gültig, letzter Versuch gestört | aktuell, letzter Abruf gestört | Voriger vollständiger Stand, auch wenn leer |
| Erfolgreich und keine Termine im Bestand | leer | Gültige leere Liste |
| Sonst gültig | aktuell | Alle passenden Termine, bei keiner Überschneidung leere Liste |

Eine erfolgreiche Bestätigung löscht die aktive Störung. Nach einem Ressourcenwechsel erst einen vollständigen neuen Abruf veröffentlichen. Ein Timer aktualisiert den Zustand bei Ablauf. Jede Anfrage prüft die Frist zusätzlich direkt vor Rückgabe. Veraltete Termine auch aus der aktuellen Entitätsanzeige entfernen. D1 setzt die Kalenderentität ab `valid_until` auf `unavailable`. Der Sensor unterscheidet weiterhin veraltet von nicht verfügbar. Der Kalenderleser meldet `stale`.

HA liefert je Entität events mit summary, start, end und optional location. Zeitpunkte tragen einen Offset, Daten bleiben YYYY-MM-DD. Keine stillen Kürzungen an Prismas Grenzen. Die Testfixture bildet normalize_events einschließlich fehlendem Schlüssel, Multimenge, Zeitformen, Überschneidung und Grenzen von 1.000 Terminen und 1 MiB je 31-Tage-Fenster nach.

### Nachweis der Gültigkeit

Sei S die letzte erfolgreiche Serverbestätigung und A die eingestellte A1. Nur für t < S + A kann eine Cache-Antwort erfolgreich sein. Prismas daraus berechnete Frist t + max_age_s endet spätestens bei S + A + max_age_s. Bei Gleichheit mit S + A meldet MBO bereits stale. Weder Cache-Lesen noch Fehler noch Neustart ändern S. Bei 24 Stunden und höchstens 3.600 Sekunden ergibt sich eine Obergrenze von 25 Stunden. Danach bleibt Prisma ohne neuen Erfolg bei unknown/input_stale.

## Fehler und Datenschutz

| Auslöser | Code | Reaktion |
|---|---|---|
| 401 oder Konto-403 | auth_required | Konto stoppen, Timer abbrechen, einmal Neu-Anmeldung und Problemmeldung auslösen. Erst nach geprüfter Anmeldung fortsetzen. |
| Kalender-403 | calendar_forbidden | Nur diese Ressource sperren und Reparatur anzeigen. |
| Kalender-404 | calendar_missing | Nur diese Ressource sperren, Discovery je Konto bündeln, eindeutige Neuzuordnung versuchen, sonst Reparatur. |
| 429, 503 | rate_limited, service_unavailable | Retry-After als Sekunden oder HTTP-Datum beachten. |
| Übrige 5xx, Zeitlimit, Netzwerk, TLS | server_error, timeout, network_error, tls_error | Gleicher begrenzter Wiederholungsplan, TLS bleibt aktiv. |
| Unlesbarer Einzeltermin | event_unreadable | Gesamten Abruf verwerfen, UID und Datum soweit lesbar im Sensor. |
| Defekter Kalender, unvollständige Antwort, Limit, Tokenwechsel, Speicherfehler | calendar_unreadable, incomplete_response, limit_exceeded, source_changed, storage_error | Kein Austausch, nächster regulärer Versuch. |

Ohne gültiges Retry-After nach 5, 30 und 120 Sekunden erneut versuchen, danach im regulären Takt. Höchstens drei Zusatzversuche, auch mit Servervorgabe. Kein Timer und kein Knopf unterläuft die Wartefrist. Erfolg setzt den Versuchszähler zurück. Bei vorübergehenden Fehlern gilt die Zustandstabelle unabhängig von der Wartezeit.

Der Verbindungssensor zeigt die Erreichbarkeit des Kontos getrennt von einzelnen Kalenderfehlern. Der Kalendersensor zeigt Zustand, letzten Servererfolg, Gültig bis, Abgedeckt bis, Terminanzahl, letzten Fehlercode und Zeitpunkt, Warnungszähler und gegebenenfalls UID und Datum. Download aus einer Positivliste ohne Termintexte, Zugangsdaten, Rohantworten oder URLs erzeugen.

Auf allen Stufen einschließlich DEBUG nur Kalendername, Code, HTTP-Status, UID und Anzahl zulassen. Keine rohen Exceptions oder Parserwarnungen durchreichen. Gleiche Fehler pro Kalender, Code und Status einmal melden, danach zählen und frühestens nach 60 Minuten zusammenfassen. Beim ersten Erfolg einmal Entwarnung geben. Reparaturtexte bleiben frei von privaten Inhalten. „Termininhalte im Diagnoseprotokoll zeigen“ erlaubt nur zusätzlich Titel und Ort im Diagnoseprotokoll. Standard und Neustart aus, bei manueller Abschaltung sofort aus, spätestens nach 60 Minuten per Timer und Fristprüfung vor jeder Ausgabe aus. Zugangsdaten nie ausgeben.

## Testplan und Übergabe

Tests mit synthetischen Daten je Paket schreiben. Erst nach AP5 gezielt lokal ausführen, dazu Lint, Format und Typprüfung. Die vollständige Suite läuft in CI.

| Paket | Nachweise |
|---|---|
| [AP1](https://github.com/Levtos/mbo/issues/3) | Test-HA lädt die Integration. Fixture-Lader und simulierte Uhr sind reproduzierbar. Manifest, HACS, hassfest und CI prüfen. |
| [AP2](https://github.com/Levtos/mbo/issues/4) | Simulierter DAV-Server für Discovery, Auswahländerung, neue und entfernte Kalender, Abwahl und Kontolöschung. 401 und Konto-403 starten genau eine Neu-Anmeldung. TLS, fremde Ziele, redigierte Diagnose und Methodenliste im Quellcode und auf der Leitung prüfen. |
| [AP3](https://github.com/Levtos/mbo/issues/5) | Ganztägig, mehrtägig, Serien mit Ausnahmen und Verschiebungen, 23/25 Stunden, Jahreswechsel, exklusives Ende, Doppelte und gleiche Titel. Leerstand, Leerraum, defekter Einzeltermin und Totalausfall. Kein Teilstand bei Limits oder Speicherfehler. Token bei identischem und erweitertem Fenster sowie Tageswechsel. Gleichzeitige Abrufe, Abwahl während Abruf, Neustart vor und nach Ablauf. |
| [AP4](https://github.com/Levtos/mbo/issues/6) | Echte HA-Serviceantwort gegen lokale Regelkopie ohne Prisma-Import prüfen. Alle Tabellenzeilen, fehlende Antwort, leere Liste, Bereichsgrenzen und gesperrte Ressourcen prüfen. R10 mit A1 von 24 und 2 Stunden, max_age_s 3600, wiederholten Treffern bis unmittelbar vor Ablauf, exakt am Ablauf und danach. S bleibt gleich, Prisma endet spätestens nach 25 bzw. 3 Stunden. |
| [AP5](https://github.com/Levtos/mbo/issues/7) | Jede Fehlerzeile mit Code und Zustand prüfen. 403 isolieren, 404 mit und ohne stabile Zuordnung, 429 mit beiden Zeitformaten, 503 mit begrenzten Wiederholungen, Netzwerk, Timeout und TLS. Gültigen Altstand bis Ablauf prüfen. Meldungen zählen, Zusammenfassung und Entwarnung prüfen. Synthetische private Werte auf allen Logstufen, in Reparaturen und Download suchen. Schalter an, aus, Neustart und Auto-Aus nach 60 Minuten prüfen. |

Nach Design-Review und Go folgen AP1 bis AP5 in Reihenfolge. Die Beta erhält eine deutsche CHANGELOG-Notiz und eine README zur HACS-Einrichtung und zum Umstieg. Erst nach grüner CI und Claudes Build-Review mergen und 0.1.0b1 veröffentlichen.

Für die Live-Abnahme richtet Benni die vier Kalender zusätzlich ein, hängt die Prisma-Verknüpfungen mit max_age_s ≤ 3600 um und vergleicht 48 Stunden lang Vollständigkeit, Abdeckung und Warnungsaufkommen. Nur vom Server angebotene Kalender sind auswählbar. Fehlende Quellen ausdrücklich melden. Die bisherige Einbindung bleibt bis zu Bennis ausdrücklicher Freigabe erhalten.
