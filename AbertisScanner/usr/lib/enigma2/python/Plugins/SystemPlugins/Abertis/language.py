"""Plugin-local interface language. Never change Enigma2's global locale."""
import os
from . import config

LANGUAGES = {"EN": "English", "FR": "Français", "AR": "العربية", "DE": "Deutsch"}


def load():
    global code
    try:
        with open(os.path.join(config.BASE_DIR, "language"), encoding="ascii") as f:
            choice = f.read().strip()
    except (OSError, UnicodeError):
        try:
            from Components.Language import language
            choice = language.getLanguage()[:2].upper()
        except (ImportError, AttributeError):
            choice = "EN"
    code = choice if choice in LANGUAGES else "EN"


def save(choice):
    global code
    if choice not in LANGUAGES:
        raise ValueError(choice)
    path = os.path.join(config.BASE_DIR, "language")
    with open(path + ".new", "w", encoding="ascii") as f:
        f.write(choice + "\n")
    os.replace(path + ".new", path)
    code = choice


load()


def tr(text):
    if code == "EN" or text not in STRINGS:
        return text
    return STRINGS[text][{"FR": 0, "AR": 1, "DE": 2}[code]]


# English key: French, Arabic, German. Keep channel names and DVB codes intact.
STRINGS = {
    "SatFinder": ("SatFinder", "SatFinder • الإشارة", "SatFinder"),
    "Manual TP": ("TP manuel", "تردد يدوي", "Manueller TP"),
    "Tune": ("Accorder", "ضبط", "Abstimmen"),
    "Beep": ("Bip", "تنبيه صوتي", "Signalton"),
    "Audio unavailable": ("Son indisponible", "الصوت غير متاح", "Ton nicht verfügbar"),
    "Tuner unavailable": ("Tuner indisponible", "الموالف غير متاح", "Tuner nicht verfügbar"),
    "Frequency (MHz)": ("Fréquence (MHz)", "التردد (MHz)", "Frequenz (MHz)"),
    "Modulation": ("Modulation", "التضمين", "Modulation"),
    "Roll-off": ("Roll-off", "معامل الانحدار", "Roll-off"),
    "Pilot": ("Pilote", "الإشارة الدليلية", "Pilot"),
    "Auto": ("Auto", "تلقائي", "Auto"),
    "Scan & bouquets": ("Recherche et bouquets", "البحث والباقات", "Suche und Bouquets"),
    "Abertis / T2-MI Live Discovery Scan": ("Abertis / T2-MI — recherche directe", "Abertis / T2-MI — بحث مباشر عن القنوات", "Abertis / T2-MI — Live-Suche"),
    "Abertis Transponders Manager": ("Gestion des transpondeurs Abertis", "إدارة ترددات Abertis", "Abertis-Transponderverwaltung"),
    "Edit Abertis Transponder": ("Modifier le transpondeur Abertis", "تعديل تردد Abertis", "Abertis-Transponder bearbeiten"),
    "ABERTIS / T2-MI  MULTI-SAT DISCOVERY SCAN": ("ABERTIS / T2-MI — recherche multi-satellites", "ABERTIS / T2-MI — بحث متعدد الأقمار", "ABERTIS / T2-MI — Suche über mehrere Satelliten"),
    "Deep scan": ("Recherche approfondie", "بحث معمق", "Tiefensuche"),
    "Markers": ("Séparateurs", "الفواصل", "Markierungen"),
    "Separate radio": ("Radio séparé", "راديو منفصل", "Radio getrennt"),
    "TV and radio in two bouquets.": ("TV et radio dans deux bouquets.", "التلفزيون والراديو في باقة منفصلة.", "TV und Radio in zwei Bouquets."),
    "Keep order": ("Garder l'ordre", "الحفاظ على الترتيب", "Reihenfolge behalten"),
    "Keep your manual order; new channels go last.": ("Conserve votre ordre manuel ; les nouvelles chaînes vont à la fin.", "يحافظ على ترتيبك اليدوي، والجديد يُضاف في الآخر.", "Behält Ihre manuelle Reihenfolge; neue Sender kommen ans Ende."),
    "%d TPs / %d PIDs": ("%d transpondeurs / %d PID", "%d ترددات / %d PID", "%d Transponder / %d PIDs"),
    "TP: %s %d MHz %s": ("TP : %s %d MHz %s", "تردد: %s %d MHz %s", "TP: %s %d MHz %s"),
    "TP: %s %d MHz %s • Outer PID %d (0x%X)": ("TP : %s %d MHz %s • PID extérieur %d (0x%X)", "تردد: %s %d MHz %s • PID خارجي %d (0x%X)", "TP: %s %d MHz %s • Außen-PID %d (0x%X)"),
    "Outer PID %d (0x%X)": ("PID extérieur %d (0x%X)", "PID خارجي %d (0x%X)", "Außen-PID %d (0x%X)"),
    "%s - %d channels": ("%s - %d chaînes", "%s - %d قناة", "%s - %d Sender"),
    "Scan Complete": ("Recherche terminée", "اكتمل البحث", "Suche fertig"),
    "TP Complete": ("Transpondeur terminé", "اكتمل التردد", "Transponder fertig"),
    "UHD TV": ("UHD", "UHD", "UHD"), "HD TV": ("HD", "HD", "HD"),
    "SD TV": ("SD", "SD", "SD"), "RADIO": ("RADIO", "راديو", "RADIO"),
    "TV": ("TV", "تلفزيون", "TV"), "HD/UHD": ("HD/UHD", "HD/UHD", "HD/UHD"),
    "DVB-S/S2": ("DVB-S/S2", "DVB-S/S2", "DVB-S/S2"),
    "FREE": ("Libre", "مفتوح", "Frei"),
    "Saved Abertis / T2-MI bouquet(s) in Favourites\nLog: /tmp/abertisscanner.log": ("Bouquet(s) Abertis / T2-MI enregistré(s) dans Favoris\nJournal : /tmp/abertisscanner.log", "تم حفظ باقات Abertis / T2-MI في المفضلة\nالسجل: /tmp/abertisscanner.log", "Abertis / T2-MI Bouquet(s) in Favoriten gespeichert\nLog: /tmp/abertisscanner.log"),
    "TV A–Z": ("TV A–Z", "تلفزيون A–Z", "TV A–Z"),
    "Longer capture and fresh tuning.": ("Nouvelle syntonisation et capture prolongée.", "إعادة ضبط التردد والتقاط البث لمدة أطول.", "Neu abstimmen und länger erfassen."),
    "Alphabetical TV, then radio. Disables markers.": ("TV par ordre alphabétique, puis radio. Désactive les séparateurs.", "التلفزيون أبجدياً ثم الراديو. يعطّل الفواصل.", "TV alphabetisch, dann Radio. Deaktiviert Markierungen."),
    "Scan report": ("Rapport de recherche", "تقرير البحث", "Suchbericht"),
    "Failed PIDs": ("PID en échec", "معرّفات فاشلة", "Fehlgeschlagene PIDs"),
    "Reason": ("Raison", "\u0627\u0644\u0633\u0628\u0628", "Grund"),
    "Astra-SM missing": ("Astra-SM manquant", "\u0645\u0644\u0641\u0627\u062a Astra-SM \u0646\u0627\u0642\u0635\u0629", "Astra-SM fehlt"),
    "Retry failed PIDs": ("Réessayer les PID en échec", "إعادة محاولة المعرّفات الفاشلة", "Fehlgeschlagene PIDs erneut suchen"),
    "Discard": ("Abandonner", "تجاهل", "Verwerfen"),
    "Restore": ("Restaurer", "استرجاع", "Wiederherstellen"),
    "Restore bouquets and playback?": ("Restaurer les bouquets et la lecture ?", "استرجاع الباقات ومسارات التشغيل؟", "Bouquets und Wiedergabe wiederherstellen?"),
    "Restored": ("Restauration terminée", "تم الاسترجاع", "Wiederhergestellt"),
    "Restore failed": ("Échec de la restauration", "فشل الاسترجاع", "Wiederherstellung fehlgeschlagen"),
    "Backup failed": ("Échec de la sauvegarde", "فشل النسخ الاحتياطي", "Sicherung fehlgeschlagen"),
    "No backups": ("Aucune sauvegarde", "لا توجد نسخ احتياطية", "Keine Sicherungen"),
    "Settings": ("Réglages", "الإعدادات", "Einstellungen"),
    "About": ("À propos", "حول البرنامج", "Über"),
    "Version": ("Version", "الإصدار", "Version"),
    "Language": ("Langue", "اللغة", "Sprache"),
    "Update": ("Mise à jour", "التحديث", "Update"),
    "Select": ("Sélectionner", "اختيار", "Auswählen"),
    "Scan Abertis, T2-MI and multistream services on OpenATV and save them in Favourites.": (
        "Recherchez les chaînes Abertis, T2-MI et multistream sur OpenATV et ajoutez-les aux favoris.",
        "ابحث عن قنوات Abertis وT2-MI والبث متعدد التدفقات على OpenATV واحفظها في المفضلة.",
        "Abertis-, T2-MI- und Multistream-Sender auf OpenATV suchen und in den Favoriten speichern."),
    "Running version": ("Version en cours", "الإصدار قيد التشغيل", "Aktive Version"),
    "Developed by": ("Développé par", "المطوّر", "Entwickelt von"),
    "Developer": ("Développeur", "المطوّر", "Entwickler"),
    "Plugin language only": ("Langue du plugin uniquement", "لغة الإضافة فقط", "Nur die Plugin-Sprache"),
    "Update now": ("Mettre à jour maintenant", "تحديث الآن", "Jetzt aktualisieren"),
    "Install the latest stable release from GitHub.": (
        "Installer la dernière version stable depuis GitHub.", "تثبيت آخر إصدار مستقر من GitHub.",
        "Die neueste stabile Version von GitHub installieren."),
    "Auto updates": ("Mises à jour auto", "التحديث التلقائي", "Auto-Updates"),
    "Check daily when idle.": ("Vérification quotidienne hors utilisation.", "تحقق يومي عند عدم الاستخدام.", "Täglich bei Inaktivität prüfen."),
    "Checking for updates...": ("Recherche de mises à jour…", "جار البحث عن تحديثات…", "Suche nach Updates…"),
    "Already up to date.": ("Déjà à jour.", "لديك أحدث إصدار.", "Bereits aktuell."),
    "Update installed. Restart the GUI.": ("Mise à jour installée. Redémarrez l’interface.", "تم التحديث. أعد تشغيل الواجهة.", "Update installiert. Oberfläche neu starten."),
    "Update failed. Please try again.": ("Échec de la mise à jour. Réessayez.", "فشل التحديث. حاول مجددا.", "Update fehlgeschlagen. Bitte erneut versuchen."),
    "Receiver busy. Try again later.": ("Récepteur occupé. Réessayez plus tard.", "الجهاز مشغول. حاول لاحقا.", "Receiver beschäftigt. Später erneut versuchen."),
    "Cannot save settings.": ("Enregistrement impossible.", "تعذر حفظ الإعدادات.", "Speichern fehlgeschlagen."),
    "ON": ("OUI", "نعم", "AN"), "OFF": ("NON", "لا", "AUS"),
    "Close": ("Fermer", "إغلاق", "Schließen"),
    "Back": ("Retour", "رجوع", "Zurück"),
    "Scan": ("Recherche", "بحث", "Suchlauf"),
    "Test Signal": ("Tester le signal", "اختبار الإشارة", "Signal testen"),
    "TUNING": ("RÉGLAGE", "ضبط", "SUCHE"),
    "LOCKED": ("SIGNAL", "إشارة", "SIGNAL"),
    "NO LOCK": ("ABSENT", "لا إشارة", "KEINS"),
    "Signal test %d/%d: %s — tuning...": ("Test %d/%d : %s — réglage…", "اختبار %d/%d: %s — ضبط…", "Test %d/%d: %s — Suche…"),
    "Signal test %d/%d: %s — LOCK SNR %d%%": ("Test %d/%d : %s — signal SNR %d%%", "اختبار %d/%d: %s — إشارة SNR %d%%", "Test %d/%d: %s — Signal SNR %d%%"),
    "Signal test %d/%d: %s — no lock (SNR %d%%)": ("Test %d/%d : %s — pas de signal (SNR %d%%)", "اختبار %d/%d: %s — لا إشارة (SNR %d%%)", "Test %d/%d: %s — kein Signal (SNR %d%%)"),
    "Signal test failed:\n%s": ("Échec du test :\n%s", "فشل اختبار الإشارة:\n%s", "Signaltest fehlgeschlagen:\n%s"),
    "Signal test failed: tuner did not accept any frequency.": (
        "Échec du test : aucune fréquence acceptée.", "فشل الاختبار: لم يقبل الموالف أي تردد.",
        "Signaltest fehlgeschlagen: Der Tuner hat keine Frequenz akzeptiert."),
    "Signal test finished:\n%d/%d transponders locked.\nOnly locked TPs will be scanned.": (
        "Test terminé :\n%d/%d transpondeurs avec signal.\nLa recherche se limitera à ces transpondeurs.",
        "انتهى الاختبار:\n%d/%d ترددات بإشارة.\nسيتم البحث في هذه الترددات فقط.",
        "Test beendet:\n%d/%d Transponder mit Signal.\nNur diese werden durchsucht."),
    "No transponders with signal left. Run the signal test again or check the dish position.": (
        "Aucun signal. Relancez le test ou vérifiez l’antenne.", "لا توجد إشارة. أعد الاختبار أو تحقق من اتجاه الطبق.",
        "Kein Signal. Test wiederholen oder Antenne prüfen."),
    "Select a satellite (OK), then press GREEN to scan.": (
        "Sélectionnez un satellite avec OK, puis appuyez sur VERT.", "اختر قمراً بزر OK ثم اضغط الزر الأخضر للبحث.",
        "Mit OK einen Satelliten wählen, dann GRÜN drücken."),
    "No Abertis data services found in lamedb.\nRun a normal transponder scan first.": (
        "Aucune donnée Abertis dans lamedb.\nLancez d’abord une recherche normale.",
        "لم يتم العثور على بيانات Abertis في lamedb.\nقم ببحث عادي أولا.",
        "Keine Abertis-Daten in lamedb.\nZuerst einen normalen Suchlauf starten."),
    "Restore the %d default transponders?": ("Restaurer les %d transpondeurs par défaut ?", "استعادة الترددات الافتراضية وعددها %d؟", "%d Standardtransponder wiederherstellen?"),
    "Delete transponder %d MHz %s (%d PIDs)?": ("Supprimer %d MHz %s (%d PID) ?", "حذف التردد %d MHz %s (%d PID)؟", "Transponder %d MHz %s (%d PIDs) löschen?"),
    "Syncing transponders from Enosat...": ("Synchronisation Enosat…", "جار مزامنة Enosat…", "Enosat-Abgleich…"),
    "Enosat sync failed:\n%s": ("Échec de la synchronisation Enosat :\n%s", "فشل مزامنة Enosat:\n%s", "Enosat-Abgleich fehlgeschlagen:\n%s"),
    "Enosat sync complete: +%d added, %d updated (%d total TPs).": (
        "Enosat : %d ajoutés, %d modifiés (%d au total).", "Enosat: إضافة %d وتحديث %d (المجموع %d).",
        "Enosat: %d neu, %d aktualisiert (%d insgesamt)."),
    "TP Manager": ("Gestion des TP", "إدارة الترددات", "TP-Verwaltung"),
    "Satellite selection": ("Sélection des satellites", "اختيار الأقمار", "Satellitenauswahl"),
    "Satellites selected: %d / %d     •     Transponders: %d": (
        "Satellites sélectionnés : %d / %d     •     Transpondeurs : %d",
        "الأقمار المختارة: %d / %d     •     الترددات: %d", "Satelliten: %d / %d     •     Transponder: %d"),
    "Visible satellites: %d / %d     •     Transponders: %d": (
        "Satellites visibles : %d / %d     •     Transpondeurs : %d",
        "الأقمار الظاهرة: %d / %d     •     الترددات: %d", "Sichtbare Satelliten: %d / %d     •     Transponder: %d"),
    "OK   Scan satellite": ("OK   Rechercher", "OK   بحث عن القمر", "OK   Satellit scannen"),
    "Orbit": ("Orbite", "المدار", "Orbit"), "Satellite": ("Satellite", "القمر", "Satellit"),
    "System": ("Système", "النظام", "System"),
    "%d transponders   /   %d PIDs": ("%d transpondeurs   /   %d PID", "%d ترددات   /   %d PID", "%d Transponder   /   %d PIDs"),
    "OK   Select satellite": ("OK   Sélectionner", "OK   اختيار القمر", "OK   Auswählen"),
    "OK   Deselect satellite": ("OK   Désélectionner", "OK   إلغاء اختيار القمر", "OK   Abwählen"),
    "OK   Show full list": ("OK   Afficher toute la liste", "OK   عرض كل اللائحة", "OK   Ganze Liste anzeigen"),
    "OK   Hide / show satellite": ("OK   Afficher / masquer", "OK   إخفاء / إظهار القمر", "OK   Ein-/Ausblenden"),
    "Show / hide satellites": ("Afficher / masquer les satellites", "إظهار / إخفاء الأقمار", "Satelliten anzeigen / ausblenden"),
    "Choose which satellites appear in the list": ("Choisissez les satellites affichés dans la liste", "اختر الأقمار التي تظهر في اللائحة", "Wählen Sie die Satelliten für die Liste"),
    "Show all satellites": ("Afficher tous les satellites", "إظهار كل الأقمار", "Alle Satelliten anzeigen"),
    "Make every satellite visible again": ("Rendre tous les satellites visibles", "إعادة إظهار جميع الأقمار", "Alle Satelliten wieder sichtbar machen"),
    "Visible": ("Visible", "ظاهر", "Sichtbar"),
    "Hidden": ("Masqué", "مخفي", "Ausgeblendet"),
    "Done": ("Terminé", "تم", "Fertig"),
    "Edit": ("Modifier", "تعديل", "Bearbeiten"),
    "Tools": ("Outils", "أدوات", "Werkzeuge"),
    "Auto-detect": ("Détection auto", "كشف تلقائي", "Autom. Suche"),
    "Find data PIDs in lamedb": ("Détecter les PID dans lamedb", "كشف معرفات البيانات في lamedb", "Daten-PIDs in lamedb suchen"),
    "Update transponders online": ("Actualiser les transpondeurs", "تحديث الترددات عبر الإنترنت", "Transponder aktualisieren"),
    "All satellites": ("Tous les satellites", "كل الأقمار", "Alle Satelliten"),
    "Select or clear the full list": ("Tout sélectionner ou désélectionner", "اختيار الكل أو إلغاء الاختيار", "Alle auswählen oder abwählen"),
    "OK   Apply": ("OK   Appliquer", "OK   تطبيق", "OK   Anwenden"),
    "Live channel scan": ("Recherche de chaînes", "البحث عن القنوات", "Sendersuchlauf"),
    "SCANNING": ("RECHERCHE", "جار البحث", "SUCHE"),
    "Services": ("Services", "الخدمات", "Dienste"), "Television": ("Télévision", "التلفزيون", "Fernsehen"),
    "Radio": ("Radio", "الراديو", "Radio"), "Feeds found": ("Flux trouvés", "التدفقات", "Datenströme"),
    "New": ("Nouveaux", "جديد", "Neu"), "Updated": ("Mis à jour", "محدث", "Aktualisiert"),
    "ALL": ("TOUS", "الكل", "ALLE"), "NEW": ("NOUVEAUX", "جديد", "NEU"),
    "UPDATED": ("MODIFIÉS", "محدث", "AKTUAL."), "KNOWN": ("CONNU", "معروف", "BEKANNT"),
    "Channel": ("Chaîne", "القناة", "Sender"), "Type": ("Type", "النوع", "Typ"),
    "Codec": ("Codec", "الترميز", "Codec"), "Access": ("Accès", "الوصول", "Zugriff"),
    "State": ("État", "الحالة", "Status"), "Zap Channel": ("Regarder", "مشاهدة", "Umschalten"),
    "Filter": ("Filtre", "تصفية", "Filter"), "Rescan": ("Relancer", "إعادة البحث", "Erneut suchen"),
    "OK  Watch     /     MENU  Transponders": ("OK  Voir   /   MENU  Transpondeurs", "OK  مشاهدة   /   MENU  الترددات", "OK  Ansehen   /   MENU  Transponder"),
    "Scanning transponders...": ("Recherche…", "جار البحث…", "Suchlauf…"),
    "Scanning transponders... %d%%": ("Recherche… %d%%", "جار البحث… %d%%", "Suchlauf… %d%%"),
    "Scanning: %d services": ("Recherche : %d services", "البحث: %d خدمات", "Suche: %d Dienste"),
    "Extracting PID %s (%d/%d)...": ("Extraction PID %s (%d/%d)…", "استخراج PID %s (%d/%d)…", "PID %s auslesen (%d/%d)…"),
    "TP %d / %d     •     %d:%02d elapsed": ("TP %d / %d     •     %d:%02d écoulées", "تردد %d / %d     •     %d:%02d", "TP %d / %d     •     %d:%02d vergangen"),
    "Starting Abertis playback service...": ("Démarrage de la lecture…", "جار تشغيل البث…", "Wiedergabe startet…"),
    "Scan cancelled.": ("Recherche annulée.", "تم إلغاء البحث.", "Suche abgebrochen."),
    "Scan finished.": ("Recherche terminée.", "انتهى البحث.", "Suche beendet."),
    "Transponders: %d/%d\nChannels found: %d": ("Transpondeurs : %d/%d\nChaînes trouvées : %d", "الترددات: %d/%d\nالقنوات: %d", "Transponder: %d/%d\nGefundene Sender: %d"),
    "Transponders": ("Transpondeurs", "الترددات", "Transponder"),
    "Transponder": ("Transpondeur", "الترانسبوندر", "Transponder"),
    "%d transponders": ("%d transpondeurs", "%d ترددات", "%d Transponder"),
    "OK  Edit transponder     /     MENU  Restore defaults": ("OK  Modifier   /   MENU  Réinitialiser", "OK  تعديل   /   MENU  استعادة الإعدادات", "OK  Bearbeiten   /   MENU  Zurücksetzen"),
    "OK  Scan transponder     /     BLUE  Edit     /     MENU  Restore defaults": ("OK  Rechercher   /   BLEU  Modifier   /   MENU  Réinitialiser", "OK  بحث عن التردد   /   أزرق  تعديل   /   MENU  استعادة الإعدادات", "OK  Transponder suchen   /   BLAU  Bearbeiten   /   MENU  Zurücksetzen"),
    "Delete": ("Supprimer", "حذف", "Löschen"), "Add": ("Ajouter", "إضافة", "Hinzufügen"),
    "Sync Enosat": ("Synchro Enosat", "مزامنة Enosat", "Enosat-Sync"),
    "Transponder settings": ("Réglages du transpondeur", "إعدادات التردد", "Transpondereinstellungen"),
    "Use the arrow keys to change values and the number keys to enter frequencies.": (
        "Utilisez les flèches pour modifier les valeurs et les chiffres pour saisir les fréquences.",
        "استعمل الأسهم لتغيير القيم والأرقام لإدخال الترددات.",
        "Werte mit den Pfeiltasten ändern und Frequenzen mit den Zifferntasten eingeben."),
    "Name": ("Nom", "الاسم", "Name"), "Frequency": ("Fréquence", "التردد", "Frequenz"),
    "Frequency (kHz)": ("Fréquence (kHz)", "التردد (kHz)", "Frequenz (kHz)"),
    "Polarisation": ("Polarisation", "الاستقطاب", "Polarisation"),
    "Horizontal": ("Horizontal", "أفقي", "Horizontal"), "Vertical": ("Vertical", "عمودي", "Vertikal"),
    "Symbol rate": ("Débit symbole", "معدل الترميز", "Symbolrate"),
    "Kind": ("Type", "النوع", "Art"),
    "Data PIDs (comma separated)": ("PID de données (séparés par des virgules)", "معرفات البيانات مفصولة بفواصل", "Daten-PIDs (kommagetrennt)"),
    "Stream Id (MIS, -1 = none)": ("ID de flux (MIS, -1 = aucun)", "معرف البث (MIS، -1 = بدون)", "Stream-ID (MIS, -1 = keine)"),
    "PLS mode": ("Mode PLS", "وضع PLS", "PLS-Modus"), "PLS code": ("Code PLS", "رمز PLS", "PLS-Code"),
    "Cancel": ("Annuler", "إلغاء", "Abbrechen"), "Save": ("Sauvegarder", "حفظ", "Speichern"),
}
