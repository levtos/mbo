# MBO für Home Assistant

MBO liest deine Mailbox.org-Kalender per CalDAV. Du bekommst eine Kalenderentität pro ausgewähltem Kalender. MBO kann keine Termine anlegen, ändern oder löschen.

## Beta 0.1.0b1 einrichten

1. Erstelle bei Mailbox.org ein Anwendungspasswort nur für CalDAV. MBO selbst erzwingt den Lesezugriff.
2. Öffne in HACS das Menü für benutzerdefinierte Repositories. Füge `https://github.com/Levtos/mbo` als Integration hinzu. Aktiviere die Anzeige von Betaversionen, lade die Beta herunter und starte Home Assistant neu.
3. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → MBO**. Gib deine Mailbox.org-Adresse und das Anwendungspasswort ein. Wähle die Kalender aus. Virtuelle Kalender ohne CalDAV-Freigabe erscheinen hier nicht.
4. Über **Konfigurieren** kannst du Kalender hinzufügen und abwählen. Plus zeigt neue, Minus fehlende Kalender. Abwählen entfernt die zugehörigen Entitäten und den lokalen Bestand. Das Konto bleibt erhalten, bis du es ganz entfernst.
5. Prüfe je Kalender Zeitraum, Intervall und Gültigkeit. Standard sind 1 Monat zurück, 25 Monate voraus, ein Abruf alle 15 Minuten und 24 Stunden Gültigkeit. Mit **Jetzt neu lesen** kannst du einen Abruf anstoßen. Bei einer Serversperre wartet MBO die Frist ab.

## Zustand prüfen

Ein leerer Kalender ist eine gültige Antwort. Nach einem vorübergehenden Fehler kannst du die letzten vollständigen Daten bis „Gültig bis“ nutzen. Danach ist die Entität nicht verfügbar. Der Statussensor zeigt „Veraltet“. Auch wenn die Berechtigung fehlt oder ein Kalender entfernt wurde, ist die Entität nicht verfügbar. Prüfe den Fehlercode und die Reparaturhinweise. Bei einem unlesbaren Termin helfen UID und Datum bei der Suche. Eine Abfrage außerhalb des gelesenen Zeitraums führt zu einem Fehler.

Home Assistant speichert Termine einschließlich Titel und Ort lokal. **HA-Backups können diese Daten enthalten.** Schütze deine Sicherungen. Der Diagnosedownload enthält keine Termintexte und keine Zugangsdaten. Wenn du „Termininhalte im Diagnoseprotokoll zeigen“ einschaltest, können Titel und Orte bei DEBUG im Protokoll stehen. Der Schalter geht nach 60 Minuten oder beim Neustart aus. Bereits geschriebene Zeilen bleiben erhalten.

## Umstieg mit Prisma

Richte MBO zusätzlich ein. Prüfe alle vier benötigten Kalender und die Abdeckung bis 24 Monate voraus. Hänge die Prisma-Verknüpfungen auf die jeweiligen `calendar.mbo_*`-Entitäten um. Stelle `max_age_s` auf höchstens 3600. Zusammen mit 24 Stunden MBO-Gültigkeit sind Daten höchstens 25 Stunden nutzbar.

Lass die bisherige Einbindung 48 Stunden zum Vergleich aktiv. Vergleiche Termine, Serien, Tagesgrenzen, Abdeckung und Warnungsaufkommen. Bei Abweichungen kannst du die Verknüpfungen zurückstellen. Entferne die alte Einbindung erst nach erfolgreicher Prüfung und ausdrücklicher Freigabe durch Benni.
