"""Prompt templates for the synthetic corpus, in the four corpus languages.

``{EMAIL}``-style slots are labelled personal data; ``{ORDER}``, ``{INVOICE}``,
``{TIMESTAMP}``, ``{DATE}``, ``{AMOUNT}``, ``{QRREF}``, ``{VERSION}`` and
``{CUSTOMER_NO}`` are hard negatives: numbers that look like personal data but are not.
"""

from types import MappingProxyType
from typing import Final

TEMPLATES: Final = MappingProxyType(
    {
        "fr_CH": (
            "Bonjour, je m'appelle {PERSON}. Pouvez-vous mettre à jour mon e-mail en {EMAIL} "
            "et mon numéro de téléphone en {PHONE} ? Merci.",
            "Merci de verser le remboursement de la facture {INVOICE} sur le compte {IBAN} "
            "au nom de {PERSON}.",
            "Assuré : {PERSON}, né le {DOB}, n° AVS {AHV}. Dossier ouvert le {DATE}.",
            "Le client {PERSON} ({EMAIL}) signale un paiement refusé avec la carte {CARD} "
            "pour la commande {ORDER}.",
            "Alerte de sécurité : connexion depuis {IP} le {TIMESTAMP} sur le compte {EMAIL}.",
            "Rappeler {PERSON} au {PHONE} au sujet de la commande {ORDER} de {AMOUNT}.",
            "La commande {ORDER} a été expédiée le {DATE} ; facture {INVOICE}, montant {AMOUNT}.",
            "Synchronisation lancée le {TIMESTAMP} (version {VERSION}), référence QR {QRREF}.",
            "Numéro client {CUSTOMER_NO}, commande {ORDER} du {DATE}.",
        ),
        "de_CH": (
            "Grüezi, mein Name ist {PERSON}. Bitte ändern Sie meine E-Mail auf {EMAIL} "
            "und meine Telefonnummer auf {PHONE}.",
            "Bitte überweisen Sie die Rückerstattung für Rechnung {INVOICE} auf das Konto "
            "{IBAN} von {PERSON}.",
            "Versicherte Person: {PERSON}, geboren am {DOB}, AHV-Nr. {AHV}. Eröffnet am {DATE}.",
            "Kunde {PERSON} ({EMAIL}) meldet eine abgelehnte Zahlung mit der Karte {CARD} "
            "für Bestellung {ORDER}.",
            "Sicherheitswarnung: Anmeldung von {IP} am {TIMESTAMP} für das Konto {EMAIL}.",
            "Bitte {PERSON} unter {PHONE} wegen Bestellung {ORDER} über {AMOUNT} zurückrufen.",
            "Bestellung {ORDER} wurde am {DATE} versandt; Rechnung {INVOICE}, Betrag {AMOUNT}.",
            "Der Sync-Job startete am {TIMESTAMP} (Version {VERSION}), QR-Referenz {QRREF}.",
            "Kundennummer {CUSTOMER_NO}, Bestellung {ORDER} vom {DATE}.",
        ),
        "it_CH": (
            "Buongiorno, sono {PERSON}. Potete aggiornare la mia e-mail a {EMAIL} "
            "e il mio numero di telefono a {PHONE}?",
            "Vi prego di versare il rimborso della fattura {INVOICE} sul conto {IBAN} "
            "intestato a {PERSON}.",
            "Assicurato: {PERSON}, nato il {DOB}, numero AVS {AHV}. Pratica aperta il {DATE}.",
            "Il cliente {PERSON} ({EMAIL}) segnala un pagamento rifiutato con la carta {CARD} "
            "per l'ordine {ORDER}.",
            "Avviso di sicurezza: accesso da {IP} il {TIMESTAMP} sull'account {EMAIL}.",
            "Richiamare {PERSON} al {PHONE} per l'ordine {ORDER} di {AMOUNT}.",
            "L'ordine {ORDER} è stato spedito il {DATE}; fattura {INVOICE}, importo {AMOUNT}.",
            "Sincronizzazione avviata il {TIMESTAMP} (versione {VERSION}), riferimento QR {QRREF}.",
            "Numero cliente {CUSTOMER_NO}, ordine {ORDER} del {DATE}.",
        ),
        "en": (
            "Hi, my name is {PERSON}. Please update my e-mail to {EMAIL} and my phone number "
            "to {PHONE}.",
            "Please refund invoice {INVOICE} to account {IBAN} held by {PERSON}.",
            "Insured person: {PERSON}, date of birth {DOB}, AHV number {AHV}. "
            "Case opened on {DATE}.",
            "Customer {PERSON} ({EMAIL}) reports a declined payment with card {CARD} "
            "for order {ORDER}.",
            "Security alert: sign-in from {IP} at {TIMESTAMP} on account {EMAIL}.",
            "Call {PERSON} back on {PHONE} about order {ORDER} for {AMOUNT}.",
            "Order {ORDER} shipped on {DATE}; invoice {INVOICE}, amount {AMOUNT}.",
            "Sync job started at {TIMESTAMP} (version {VERSION}), QR reference {QRREF}.",
            "Customer number {CUSTOMER_NO}, order {ORDER} of {DATE}.",
        ),
    }
)

# Faker locale per corpus language. Faker's it_CH has no person provider, so Italian
# names come from it_IT.
FAKER_LOCALES: Final = MappingProxyType(
    {"fr_CH": "fr_CH", "de_CH": "de_CH", "it_CH": "it_IT", "en": "en_US"}
)

MONTH_NAMES: Final = MappingProxyType(
    {
        "fr_CH": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
                  "septembre", "octobre", "novembre", "décembre"),
        "de_CH": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
                  "September", "Oktober", "November", "Dezember"),
        "it_CH": ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
                  "agosto", "settembre", "ottobre", "novembre", "dicembre"),
        "en": ("January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"),
    }
)  # fmt: skip
