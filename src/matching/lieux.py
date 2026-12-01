"""Noms de lieux du réseau : normalisation, affichage et comparaison.

Les itinéraires officiels AFTU sont publiés en majuscules, sans accents et avec
leurs variantes (« GIRATOIRE LIBERTE VI », « TERMINUS GARE PETERSEN »,
« KHARYALLA »). L'utilisateur, lui, dit « Liberté 6 », « Petersen », « Khar Yalla ».
Ce module ramène les deux à une même forme de travail pour les comparer.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

# Mots qui ne désignent pas le lieu lui-même : « Terminus Gare de Colobane »
# et « Colobane » doivent être reconnus comme le même endroit.
MOTS_GENERIQUES = {
    "terminus", "terminnus", "termnus", "termibus", "gare", "arret", "station",
    "croisement", "carrefour", "rond", "point", "giratoire",
    "de", "des", "du", "la", "le", "les", "l", "d", "et", "x", "a", "au", "aux",
}

ABREVIATIONS = {
    "gd": "grand", "rte": "route", "av": "avenue", "bld": "boulevard", "bd": "boulevard",
    "rd": "rond", "pt": "point", "st": "saint", "ste": "sainte",
}

CHIFFRES_ROMAINS = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6",
    "vii": "7", "viii": "8", "ix": "9",
    # Le LLM ou l'ASR écrit aussi les numéros en lettres : « Liberté six ».
    "un": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5", "six": "6",
    "senk": "5", "sis": "6", "siss": "6", "sixe": "6", "sise": "6", "sees": "6",
    "siis": "6", "siks": "6",
}
# Le chiffre romain n'est converti qu'après ces mots : « V » seul ne veut rien dire.
# « Liberté VI » = « Liberté 6 » (Tata 1, 2, 29, 30, 31 : « Giratoire Liberté VI ») ;
# de même pour les Sicap, les HLM et Grand Yoff (« HLM V », « Grand Yoff II »).
AVANT_NUMERO = {
    "liberte", "hamo", "unite", "unites", "jaxaay", "gorom", "palais",
    "sicap", "hlm", "yoff",
}

# Surnoms et formes courantes qui ne se déduisent pas de l'orthographe. Les deux
# côtés de la comparaison passent par cette table.
ALIAS = {
    "leclerc": "place leclerc",
    "ucad": "universite cheikh anta diop",
    "universite": "universite cheikh anta diop",
    # Les étudiants disent « la fac » : l'UCAD, la Cité universitaire de Dakar.
    # Les gares de l'université (Dem Dikk 1, 7, 23, 502A ; Tata 24, 37, 38, 54,
    # 58, 62, 71, 84) s'y retrouvent toutes.
    "fac": "universite cheikh anta diop",
    "faculte": "universite cheikh anta diop",
    # Variantes de « Médina » vues par l'ASR. « medine » (Grand Médine) reste à
    # part : c'est un autre lieu, on ne le rabat pas sur Médina.
    "madiina": "medina",
    "madina": "medina",
    "mediina": "medina",
    "stade lss": "stade leopold sedar senghor",
    "stade l s s": "stade leopold sedar senghor",
    "aeroport lss": "aeroport",
    "aeroport l s senghor": "aeroport",
    "aeroport leopold sedar senghor": "aeroport",
    "kharyalla": "khar yalla",
    "sacree coeur": "sacre coeur",
    "pattesd oie": "patte d oie",
    "lat dior": "lat dior",
    # Formes parlées entendues dans la collecte, ramenées au nom d'arrêt.
    # Sahm (Fass/Colobane) : l'arrêt s'écrit Sahm, SAHM ou SHAM selon la ligne.
    # « sam notaire », lui, reste l'arrêt de Guédiawaye (la clé complète ne
    # contient pas seulement « sam »).
    "sam": "sahm",
    "saam": "sahm",
    "sham": "sahm",
    "dalale diame": "hopital dalal diam",
    "dalal diam": "hopital dalal diam",
    # « Yoff Tonghor » est un quartier de Yoff : les lignes de Yoff conviennent.
    "yoff tonghor": "yoff",
    # « Yarakh » n'a pas d'arrêt à son nom : on le rabat sur « Route de Yarakh »
    # (lignes 40/41), l'arrêt du secteur (le géocodage le place à 1079 m).
    "yarakh": "route de yarakh",
    # Yeumbeul tel que l'ASR ou le LLM l'écrivent (retours testeurs du 20/11).
    "yambal": "yeumbeul",
    "yambel": "yeumbeul",
    "yembal": "yeumbeul",
    "yembeul": "yeumbeul",
    "yeumbel": "yeumbeul",
    # Wakhinane Nimzatt est un arrondissement de Guédiawaye.
    "wakhinane nimzatt": "guediawaye",
    "wakhinane nimzat": "guediawaye",
    # « Grand Médine » (HLM, à Grand Yoff) n'est PAS la Médina de Dakar.
    "grand medine": "hlm grand medine",
    # « Sicap Liberté » est le quartier Liberté, pas « SICAP Mbao ».
    "sicap liberte": "liberte",
    # Palais 1 et Palais 2 sont deux terminus voisins du même quartier : pour qui
    # dit « Palais », une ligne vers l'un ou l'autre convient.
    "palais 1": "palais",
    "palais 2": "palais",
    # Le rond-point de l'école Mariste est aux Maristes (Hann).  Sans cela, seul
    # « Keur Ngoor (Rond-Point École Mariste) » portait ces mots : l'usager était
    # envoyé à Keur Ngoor.  « Keur Ngoor » dit tel quel trouve toujours cet arrêt.
    "ecole mariste": "maristes",
    "ecole maristes": "maristes",
    "mariste": "maristes",
    "hann maristes": "maristes",
    "hann mariste": "maristes",
    # Mêmes noms dits à l'oral que les réécritures de extract_intent.py : le
    # LLM renvoie la forme entendue (« Anne Mariste », « Teungedj »), c'est
    # ici qu'elle rejoint l'arrêt du réseau.
    "hane mariste": "maristes",
    "hane maristes": "maristes",
    "anne mariste": "maristes",
    "anne maristes": "maristes",
    # Hann Bel Air : aucun arrêt à son nom, mais un usager natif le place juste
    # à côté de Hann Maristes, près de Colobane. Jamais les « Rocade Fann
    # Bel-Air », qui sont à Fann.
    "hann bel air": "maristes",
    "hann belair": "maristes",
    "hane bel air": "maristes",
    "hane belair": "maristes",
    "anne bel air": "maristes",
    "anne belair": "maristes",
    # Teunguej : le quartier des gares de Rufisque.
    "teungueth": "rufisque",
    "teungedj": "rufisque",
    "tengedj": "rufisque",
    "tengeej": "rufisque",
}
# « Sicap Liberté 6 » est le quartier Liberté 6 (la SICAP a bâti les Liberté).
ALIAS.update({f"sicap liberte {n}": f"liberte {n}" for n in range(1, 7)})

# Les deux aéroports de Dakar. Alias appliqués à la DEMANDE seulement, jamais au
# nom d'un arrêt : l'arrêt « Aéroport » des Tata 35, 36 et 61 est l'ancien
# aéroport de Yoff (LSS), et l'arrêt « Blaise Diagne » de Dem Dikk 11 est
# l'avenue de la Médina. Appliqués des deux côtés, ils seraient devenus l'AIBD.
# - AIBD (Diass) : « aéroport Blaise Diagne », « Blaise Diagne », « AIBD »,
#   « Diass » (data/reference/verification_ecarts.md, partie 4).
# - Ancien aéroport Léopold Sédar Senghor (Yoff) : « aéroport Yoff »,
#   « aéroport Senghor », « Léopold Sédar Senghor », « LSS ». Ils rejoignent la
#   forme « aeroport » des arrêts « Aéroport » et « Aéroport LSS » (ALIAS).
# - « aéroport » SEUL est ambigu (AEROPORT_AMBIGU) : MoteurV2 propose les deux.
# Jamais « Avenue » ni « Lycée Blaise Diagne », ni « Stade » ou « Avenue Léopold
# Sédar Senghor » : ces noms gardent leurs mots et ne tombent pas sur ces clés.
# « aydapoor » : « aéroport » chez les locuteurs wolof plus âgés, avec ses
# formes ASR (« ayda poor », « aydaapoor », « aydapor », « aydaporr », « aydapoore »).
_AEROPORT = (
    "aeroport", "aeroports", "earoport", "ayeropoor", "ayeroport", "ayeropor",
    "aydapoor", "ayda poor", "aydaapoor", "aydapor", "aydaporr", "aydapoore",
)
AIBD = "AIBD"
AEROPORT_LSS = "Aéroport LSS"
AEROPORT_AMBIGU = {_mot for _mot in _AEROPORT} | {f"{_mot} international" for _mot in _AEROPORT}
ALIAS_DEMANDE: dict[str, str] = {
    "blaise diagne": "aibd", "diass": "aibd",
    "lss": "aeroport", "l s s": "aeroport", "leopold sedar senghor": "aeroport",
}
for _mot in _AEROPORT:
    for _suite in (" aibd", " blaise diagne", " international blaise diagne",
                   " internationale blaise diagne", " international aibd", " diass"):
        ALIAS_DEMANDE[_mot + _suite] = "aibd"
    for _suite in (" yoff", " senghor", " leopold senghor", " leopold sedar senghor", " lss",
                   " l s s", " l s senghor", " international leopold sedar senghor"):
        ALIAS_DEMANDE[_mot + _suite] = "aeroport"


def aeroport_ambigu(lieu: object) -> bool:
    """Vrai pour « aéroport » dit seul : l'AIBD (Diass) ou l'ancien aéroport de Yoff."""
    return " ".join(_jetons(str(lieu or ""))) in AEROPORT_AMBIGU


# Homonymes : un arrêt qui porte ce nom ET l'un de ces mots est un autre lieu,
# qu'on ne propose qu'à qui dit aussi ce mot. « MARCHE COLOBANE RUFISQUE »
# (Tata 57) et « COLOBANE RUFISQUE » (Tata 74) sont au quartier Colobane Gouye
# Mouride, à Rufisque : « Colobane » seul est la gare de Dakar (Tata 60,
# Colobane -> Rufisque, envoyait à Rufisque en 14 min).
HOMONYMES = {"colobane": {"rufisque"}}
# Premiers mots d'une voie : « Route de Rufisque » n'est pas Rufisque.
VOIES = {
    "rue", "rues", "avenue", "boulevard", "route", "autoroute", "rocade", "allees",
    "echangeur", "branche", "voie", "voies", "canal", "piste", "ancienne", "prolongement",
    "retour", "sortie", "peage", "virage", "passage",
}

# Grands quartiers qu'aucun arrêt ne nomme tel quel, mais que plusieurs arrêts
# couvrent. Nommer le quartier revient à accepter n'importe lequel de ces arrêts :
# la comparaison garde le meilleur, ligne par ligne.
QUARTIERS = {
    # Le Plateau est le centre-ville de Dakar. Aucun arrêt ne porte ce nom, mais
    # le quartier en regroupe plusieurs. « Sandaga », cité comme repère, n'existe
    # pas dans le réseau.
    "plateau": (
        "Place de l'Indépendance",
        "Petersen",
        "Lat Dior",
        "Palais",
        "Place Leclerc",
        "Marché Tilène",
        "Centre-Ville",
        "Hôtel de Ville",
    ),
}


# Arrêts « faux amis » : le nom porte celui d'un quartier, mais l'arrêt n'y est
# pas — un garage ou une sortie d'autoroute nommés d'après leur destination. Ils
# ne doivent JAMAIS servir à reconnaître ce quartier. Ligne 71, « Garage
# Guédiawaye » est à Dakar, entre HLM et Bène Tally ; lignes 24 et 31, « Sortie
# Pikine » est sur l'autoroute. On ne garde que le mot d'équipement : une
# demande explicite « Garage Guédiawaye » retrouve quand même l'arrêt.
FAUX_AMIS = {
    "garage guediawaye": ["garage"],
    "sortie pikine": ["sortie"],
    # Voies nommées d'après un lieu qu'elles desservent, mais situées ailleurs :
    # « Route de Rufisque » est à Dakar (16,7 km de Rufisque), « Route de Ouakam »
    # à 3,2 km d'Ouakam, « Allées Médina ZAC » hors de la Médina de Dakar.
    "route de rufisque": ["route"],
    "route de ouakam": ["route"],
    "allees medina zac": ["allees", "zac"],
}


def sans_accents(texte: str) -> str:
    texte = unicodedata.normalize("NFD", str(texte).lower().replace("œ", "oe"))
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


@lru_cache(maxsize=16384)
def nom_exact(nom: str) -> str:
    """Le nom tel qu'écrit, sans casse, accents ni ponctuation, abréviations comprises.

    « Av Cheikh Anta Diop » reste distinct de « Avenue Cheikh Anta Diop » : la
    Tata 42 a le premier côté Ouakam, loin de l'UCAD.
    """
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(nom)).split())


# Arrêts AFTU nommés d'après une rue ou un repère, reliés au lieu qu'ils
# desservent (data/corrections/lieux_arrets_aftu.csv, une source par ligne).
# Seulement quand le lien est sûr, par le nom EXACT de la fiche AFTU :
# « AV CHEIKH ANTA DIOP » (Tata 42, côté Ouakam ; Tata 47, incertain) n'y est pas.
LIENS_AFTU_CSV = Path(__file__).resolve().parents[2] / "data" / "corrections" / "lieux_arrets_aftu.csv"
# Un arrêt relié passe après un arrêt qui porte le nom du lieu : sa position
# (un point au milieu de la rue) n'est pas celle du lieu. 0,85 : au plus TOLERANCE
# (0,15) sous un nom exact, et pas plus de TOLERANCE au-dessus d'un arrêt situé
# dans le quartier (0,7) : Parcelles -> UCAD garde la Tata 38 (Police Parcelles)
# à côté de la Tata 25 (Avenue Cheikh Anta Diop).
NOTE_ARRET_RELIE = 0.85


def _lire_liens_aftu(chemin: Path = LIENS_AFTU_CSV) -> dict[str, tuple[str, ...]]:
    liens: dict[str, list[str]] = {}
    if not chemin.exists():
        return {}
    with open(chemin, newline="", encoding="utf-8-sig") as fichier:
        for rangee in csv.DictReader(fichier):
            if (rangee.get("source") or "").strip():
                cle = nom_exact(rangee["arret_aftu"])
                # Nos itinéraires retirent « Terminus » du nom de fiche :
                # « TERMINUS UCAD (CLAUDEL) » y est « UCAD (Claudel) ». Le lien
                # garde le nom exact de la fiche et vaut aussi pour cette forme.
                cles = [cle]
                if cle.startswith("terminus ") and not cle[len("terminus "):].isdigit():
                    cles.append(cle[len("terminus "):])
                for une_cle in cles:
                    liens.setdefault(une_cle, []).append(rangee["lieu"].strip())
    return {cle: tuple(lieux) for cle, lieux in liens.items()}


LIENS_AFTU = _lire_liens_aftu()


def _calcul_jetons(texte: str) -> list[str]:
    brut = re.sub(r"[^a-z0-9]+", " ", sans_accents(texte)).split()
    # Un faux ami perd le nom du quartier : sinon « Garage Guédiawaye » vaudrait
    # « Guédiawaye ».
    brut = FAUX_AMIS.get(" ".join(brut), brut)
    sortie: list[str] = []
    for mot in brut:
        mot = ABREVIATIONS.get(mot, mot)
        if mot in CHIFFRES_ROMAINS and sortie and sortie[-1] in AVANT_NUMERO:
            mot = CHIFFRES_ROMAINS[mot]
        sortie.append(mot)
    return [m for m in sortie if m not in MOTS_GENERIQUES]


@lru_cache(maxsize=16384)
def _jetons(texte: str) -> tuple[str, ...]:
    return tuple(_calcul_jetons(texte))


# Les clés des alias de la demande, sous la forme que produit _jetons (« l s s »
# perd son « l », mot générique) : sinon certaines ne seraient jamais trouvées.
ALIAS_DEMANDE.update({" ".join(_jetons(cle)): cible for cle, cible in list(ALIAS_DEMANDE.items())})


def jetons(texte: str) -> list[str]:
    """Mots significatifs d'un nom de lieu, dans l'ordre (alias résolus)."""
    base = _jetons(str(texte))
    alias = ALIAS.get(" ".join(base))
    return list(_jetons(alias)) if alias else list(base)


def jetons_demande(texte: str) -> list[str]:
    """Jetons d'un lieu DEMANDÉ : ceux de `jetons`, plus les alias de la demande (AIBD)."""
    alias = ALIAS_DEMANDE.get(" ".join(_jetons(str(texte))))
    return list(_jetons(alias)) if alias else jetons(texte)


@lru_cache(maxsize=4096)
def parties(texte: str) -> tuple[str, ...]:
    """« Liberté 5 (Dieuppeul) » -> le nom entier, « Liberté 5 », « Dieuppeul ».

    Chaque partie désigne le lieu : l'usager (ou la fiche de référence) précise
    un quartier par un autre. Sans parenthèses, le nom seul.
    """
    texte = str(texte or "")
    if "(" not in texte:
        return (texte,)
    sortie = [texte, re.sub(r"\(.*?\)", " ", texte)]
    for dedans in re.findall(r"\((.*?)\)", texte):
        # « (Dieuppeul/Derklé) » : deux noms du même endroit. Pas la virgule :
        # dans « Grand Yoff (HLM, stade LSS) », « HLM » seul serait un autre quartier.
        sortie += dedans.split("/")
    return tuple(dict.fromkeys(p.strip() for p in sortie if p.strip()))


def forme(texte: str) -> str:
    """Forme de travail d'un lieu : jetons significatifs joints par des espaces."""
    return " ".join(jetons(texte))


def _proches(a: str, b: str) -> bool:
    """Deux mots presque identiques (« guediawaye » / « guediewaye », « thiandom »)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.85


# Mots qui font d'un nom un autre lieu : « Grand Yoff » n'est pas Yoff (3 km),
# « Grand Médine » n'est pas Médine, « Grand Mbao » n'est pas Mbao. Un arrêt
# qui porte ce mot ne répond pas à une demande qui ne le dit pas.
MOTS_AUTRE_LIEU = {"grand"}


@lru_cache(maxsize=131072)
def _score_brut(q: tuple[str, ...], s: tuple[str, ...]) -> float:
    if q == s:
        return 1.0
    if any(mot in s and mot not in q for mot in MOTS_AUTRE_LIEU):
        return 0.0
    if all(mot in s for mot in q):
        return 0.5 + 0.5 * len(q) / len(s)
    if all(any(_proches(mot, m) for m in s) for mot in q):
        return 0.45 + 0.45 * len(q) / len(s)
    # Mots collés par l'ASR ou l'opérateur : « kharyalla », « taliboubess ».
    # Jamais avec un numéro : « unite1 » est dans « unite15 », mais l'Unité 1
    # des Parcelles n'est pas l'Unité 15.
    colle_q, colle_s = "".join(q), "".join(s)
    if any(mot.isdigit() for mot in q):
        return 0.0
    if len(colle_q) >= 5 and colle_q in colle_s:
        return 0.45 + 0.45 * len(colle_q) / len(colle_s)
    return 0.0


def _variantes_quartier(requete: str) -> tuple[str, ...] | None:
    """Les arrêts qui représentent le quartier demandé, ou None.

    « Plateau » et « Dakar Plateau » désignent le même quartier : dès qu'un mot
    de la requête est un quartier connu, on renvoie ses arrêts.
    """
    for mot in jetons(requete):
        if mot in QUARTIERS:
            return QUARTIERS[mot]
    return None


def score(requete: str, arret: str, liens: bool = True) -> float:
    """Ressemblance entre un lieu demandé et un arrêt, entre 0 et 1.

    1.0 : même lieu. Entre 0 et 1 : tous les mots demandés sont dans l'arrêt
    (« Liberté 6 » dans « Giratoire Liberté VI »), d'autant mieux noté que
    l'arrêt a peu de mots en plus. 0 : rien de commun. Un grand quartier
    (« Plateau ») vaut le meilleur de ses arrêts. Un nom avec parenthèses
    (« Liberté 5 (Dieuppeul) ») vaut la meilleure de ses parties.

    `liens=False` ignore les arrêts AFTU reliés à un lieu (LIENS_AFTU) : le
    réseau v2 range « Av Cheikh Anta Diop » (Tata 42, Ouakam) sous le même nom
    normalisé que « Avenue Cheikh Anta Diop », qui seul est relié à l'UCAD.
    """
    return max(_score_entier(morceau, arret, liens) for morceau in parties(requete))


def relie(arret: str) -> bool:
    """Vrai si cet arrêt (nom exact) est relié à un lieu par data/corrections/lieux_arrets_aftu.csv."""
    return nom_exact(arret) in LIENS_AFTU


def _score_entier(requete: str, arret: str, liens: bool = True) -> float:
    """`score` pour un nom pris d'un seul bloc (parenthèses déjà séparées)."""
    variantes = _variantes_quartier(requete)
    if variantes is not None:
        return max(score(variante, arret, liens) for variante in variantes)

    note = _score_nom(requete, arret)
    # Arrêt AFTU nommé d'après une rue, relié au lieu qu'il dessert.
    for lieu in LIENS_AFTU.get(nom_exact(arret), ()) if liens else ():
        note = max(note, NOTE_ARRET_RELIE * _score_nom(requete, lieu))
    return note


def _score_nom(requete: str, arret: str) -> float:
    q = jetons_demande(requete)
    s = jetons(arret)
    if not q or not s:
        return 0.0
    # « Colobane » seul n'est jamais « Marché Colobane Rufisque ».
    for nom, precisions in HOMONYMES.items():
        if nom in q and nom in s and any(m in s for m in precisions) and not any(m in q for m in precisions):
            return 0.0
    # Lot Q2 : un numéro de quartier suit son quartier. « Liberté 2 » n'est pas
    # « 2 Voies Liberté 6 » : le 2 y est le nombre de voies, et Liberté porte 6.
    for i, mot in enumerate(q):
        if i and mot.isdigit() and not q[i - 1].isdigit() and q[i - 1] in s:
            if not any(s[j] == q[i - 1] and j + 1 < len(s) and s[j + 1] == mot for j in range(len(s))):
                return 0.0
    brut = _score_brut(tuple(q), tuple(s))
    # Une rue ou une route qui porte le nom d'un quartier (« Route de Rufisque »)
    # n'est pas ce quartier : on la note moins bien qu'un vrai arrêt.
    if s[0] in VOIES and q[0] not in VOIES:
        return 0.7 * brut
    return brut


# --------------------------------------------------------------------------- #
# Affichage
# --------------------------------------------------------------------------- #

ACCENTS = {
    "liberte": "Liberté", "guediawaye": "Guédiawaye", "guediewaye": "Guédiawaye",
    "camberene": "Cambérène", "medina": "Médina", "medine": "Médine",
    "diamaguene": "Diamaguène", "thiawlene": "Thiawlène", "derkle": "Derklé",
    "ndiareme": "Ndiarème", "aeroport": "Aéroport", "ecole": "École", "eglise": "Église",
    "cite": "Cité", "marche": "Marché", "prefecture": "Préfecture", "lycee": "Lycée",
    "hopital": "Hôpital", "universite": "Université", "senegal": "Sénégal",
    "leopold": "Léopold", "sedar": "Sédar", "emergence": "Émergence", "college": "Collège",
    "sebikhotane": "Sébikotane", "sebikotane": "Sébikotane", "mbedou": "Mbédou",
    "allees": "Allées", "peage": "Péage", "securite": "Sécurité", "entree": "Entrée",
    "maraichers": "Maraîchers", "cimetiere": "Cimetière", "etage": "Étage",
    "penitence": "Pénitence", "sacree": "Sacré", "sacre": "Sacré", "coeur": "Cœur",
    "hotel": "Hôtel", "routiere": "routière", "mole": "Môle", "prolongee": "Prolongée",
    "tapee": "Tapée", "unites": "Unités", "unite": "Unité", "general": "Général",
    "degagement": "Dégagement", "tilene": "Tilène", "cinema": "Cinéma",
    "aere": "Aéré", "hygiene": "Hygiène", "obelisque": "Obélisque", "siege": "Siège",
}
MAJUSCULES = {
    "hlm", "ucad", "lss", "sips", "sde", "mtoa", "apix", "scoa", "seras", "capa", "rts",
    "cto", "vdn", "zac", "pai", "bceao", "sicap", "sedima", "sonadis", "sococim", "capec",
    "sagef", "socabeg", "cocehas", "asecna", "sotrac", "safco", "sahm", "sham", "jvc",
    "aibd", "ii", "iii", "iv", "vi", "ue", "p11", "scat",
}
MINUSCULES = {"de", "des", "du", "la", "le", "les", "et", "aux", "au", "à"}


def joli(nom: str) -> str:
    """« TERMINUS GARE DE COLOBANE » -> « Gare de Colobane » (sans le mot terminus)."""
    texte = re.sub(r"^\s*(terminus|terminnus|termnus|arret)\s+", "", nom.strip(), flags=re.I)
    # Un numéro collé au mot (« RUE10 PIKINE », « Rue9bis ») reste lisible :
    # on sépare le numéro. Les codes d'une seule lettre (« P11 », « R802 ») sont
    # laissés tels quels.
    texte = re.sub(r"([^\W\d_]{2,})(\d)", r"\1 \2", texte)
    texte = texte.replace("’", "'").strip(" .-–")
    mots = []
    for i, mot in enumerate(texte.split()):
        bas = mot.lower()
        prefixe = "(" if bas.startswith("(") else ""
        suffixe = ")" if bas.endswith(")") else ""
        corps = bas.strip("()")
        cle = sans_accents(corps).strip("'.,")
        if corps.startswith(("d'", "l'")):
            reste = corps[2:]
            mots.append(prefixe + corps[:2] + ACCENTS.get(sans_accents(reste), reste.capitalize()) + suffixe)
        elif cle in MAJUSCULES:
            mots.append(mot.upper())
        elif i > 0 and cle in MINUSCULES:
            mots.append(bas)
        elif cle in ACCENTS:
            mots.append(prefixe + ACCENTS[cle] + suffixe)
        else:
            mots.append(prefixe + "-".join(p[:1].upper() + p[1:] for p in corps.split("-")) + suffixe)
    return " ".join(mots)


# --------------------------------------------------------------------------- #
# Liste des lieux à reconnaître dans une phrase
# --------------------------------------------------------------------------- #

PREFIXES_RETIRABLES = re.compile(
    r"^(croisement|carrefour|rond-point( de)?|giratoire( de)?|station|gare( routière)?( de| des)?"
    r"|poste de police|police( des| de)?|2 voies( de)?|deux voies|entrée|terminus)\s+",
    re.I,
)

# Morceaux d'itinéraire qui ne sont pas des lieux qu'on demande.
BRUIT = {
    "par bassin retention", "face autoroute", "marche", "eglise", "auto route", "r802",
    "ue 02", "par station titan", "dakar", "port", "corniche", "g dakar",
    "derriere hopital dalal diam", "pharmicie abdourahmane", "toure",
}


def lieux_reconnaissables(arrets: list[str]) -> list[str]:
    """Noms de lieux à proposer au LLM et à l'extraction locale.

    Part des arrêts du réseau, écarte les rues et routes (« Rue 34 »,
    « Route des Niayes »), sépare les précisions entre parenthèses
    (« Gadaye (Guédiawaye) » donne aussi « Guédiawaye ») et ajoute la forme
    sans préfixe (« Croisement Cambérène » donne aussi « Cambérène »).
    """
    vus: dict[str, str] = {}

    def ajouter(nom: str) -> None:
        nom = nom.strip(" ()-–:")
        mots = jetons(nom)
        if not mots or mots[0] in VOIES or mots[0] in {"unite", "unites", "rues"}:
            return
        cle = " ".join(mots)
        if len(cle) < 3 or cle.replace(" ", "").isdigit() or cle in BRUIT:
            return
        # À forme égale, on garde le nom le plus court (« Petersen » plutôt que
        # « Gare Petersen ») : c'est celui que les gens disent.
        if cle not in vus or len(nom) < len(vus[cle]):
            vus[cle] = nom

    for arret in arrets:
        principal = re.sub(r"\(.*?\)", "", arret).strip()
        ajouter(principal)
        sans_prefixe = PREFIXES_RETIRABLES.sub("", principal)
        if sans_prefixe != principal:
            ajouter(sans_prefixe)
        for precision in re.findall(r"\((.*?)\)", arret):
            for morceau in precision.split("/"):
                ajouter(joli(morceau))
    return sorted(vus.values(), key=sans_accents)
