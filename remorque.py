import json
import math
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from fpdf import FPDF

LONGUEUR_REMORQUE = 53 * 12  # pouces
COLONNES = ["Largeur (po)", "Longueur (po)", "Quantité"]
FORMATS = {"48 × 40": (48, 40), "48 × 48": (48, 48), "42 × 42": (42, 42)}
COULEURS = ["#e8a33d", "#3d8bd4", "#4caf7a", "#c2607a", "#8d72c9", "#4bb3b3"]
MAX_PALETTES = 300
FICHIER = Path(__file__).with_name("chargements.json")

st.set_page_config(page_title="Calculateur Remorque", page_icon="🚛", layout="centered")

if "base" not in st.session_state:
    st.session_state.base = pd.DataFrame(columns=COLONNES, dtype="Int64")
    st.session_state.courant = st.session_state.base
    st.session_state.version = 0
    st.session_state.largeur_utile = 99
    st.session_state.rotation = True


def remplacer_liste(df):
    st.session_state.base = df.astype("Int64").reset_index(drop=True)
    st.session_state.courant = st.session_state.base
    st.session_state.version += 1  # recrée le tableau avec les nouvelles données


def ajouter_format(largeur, longueur):
    ligne = pd.DataFrame([[largeur, longueur, 1]], columns=COLONNES, dtype="Int64")
    remplacer_liste(pd.concat([st.session_state.courant, ligne]))


def effacer():
    remplacer_liste(pd.DataFrame(columns=COLONNES))


def lire_chargements():
    if not FICHIER.exists():
        return {}
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st.error(f"Impossible de lire {FICHIER.name}. Le fichier n'a pas été modifié.")
        st.stop()


def ecrire_chargements(chargements):
    FICHIER.write_text(
        json.dumps(chargements, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def sauvegarder():
    nom = st.session_state.nom_chargement.strip()
    lignes = st.session_state.courant.dropna().astype(int).values.tolist()
    if not nom or not lignes:
        st.toast("Entrez un nom et au moins une ligne de palettes.")
        return
    chargements = lire_chargements()
    chargements[nom] = {
        "lignes": lignes,
        "largeur_utile": st.session_state.largeur_utile,
        "rotation": st.session_state.rotation,
    }
    ecrire_chargements(chargements)
    st.toast(f"Chargement « {nom} » sauvegardé.")


def charger():
    nom = st.session_state.choix
    donnees = lire_chargements()[nom]
    st.session_state.largeur_utile = donnees["largeur_utile"]
    st.session_state.rotation = donnees["rotation"]
    st.session_state.nom_chargement = nom
    remplacer_liste(pd.DataFrame(donnees["lignes"], columns=COLONNES))


def supprimer():
    chargements = lire_chargements()
    chargements.pop(st.session_state.choix, None)
    ecrire_chargements(chargements)


def creer_pdf(titre, plan, formats, largeur_utile, longueur_utilisee):
    def latin(texte):  # les polices de base du PDF sont limitées au latin-1
        return texte.encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF(orientation="L", format="Letter")
    pdf.add_page()

    def ligne(texte, taille=11, style=""):
        pdf.set_font("Helvetica", style, taille)
        pdf.cell(0, 7, latin(texte), new_x="LMARGIN", new_y="NEXT")

    ligne(titre or "Fiche de chargement", 16, "B")
    ligne(f"Date : {date.today():%Y-%m-%d}")
    ligne(f"Palettes placées : {len(plan)}")
    ligne(
        f"Espace utilisé : {longueur_utilisee / 12:.1f} pi sur 53 pi "
        f"({longueur_utilisee / LONGUEUR_REMORQUE * 100:.1f} %)"
    )
    ligne(f"Largeur intérieure : {largeur_utile} po")
    if longueur_utilisee > LONGUEUR_REMORQUE:
        ligne("ATTENTION : le chargement dépasse une remorque (ligne rouge).", 12, "B")

    echelle = pdf.epw / max(LONGUEUR_REMORQUE, longueur_utilisee)
    x0, y0 = pdf.l_margin, pdf.get_y() + 3
    pdf.set_fill_color(236, 239, 243)
    pdf.rect(x0, y0, LONGUEUR_REMORQUE * echelle, largeur_utile * echelle, style="DF")
    pdf.set_font("Helvetica", "", 7)
    for groupe, x, y, w, l in plan:
        couleur = COULEURS[groupe % len(COULEURS)]
        pdf.set_fill_color(*(int(couleur[i:i + 2], 16) for i in (1, 3, 5)))
        px, py = x0 + y * echelle, y0 + x * echelle
        pdf.rect(px, py, l * echelle, w * echelle, style="DF")
        pdf.set_xy(px, py)
        pdf.cell(l * echelle, w * echelle, str(groupe + 1), align="C")
    if longueur_utilisee > LONGUEUR_REMORQUE:
        limite = x0 + LONGUEUR_REMORQUE * echelle
        pdf.set_draw_color(220, 0, 0)
        pdf.line(limite, y0, limite, y0 + largeur_utile * echelle)

    pdf.set_xy(x0, y0 + largeur_utile * echelle + 2)
    ligne("Avant à gauche, portes à droite.", 9)
    for (a, b), groupe in formats.items():
        quantite = sum(1 for palette in plan if palette[0] == groupe)
        ligne(f"{groupe + 1} : {quantite} × ({a} po × {b} po)")
    return bytes(pdf.output())


def placer(palettes, largeur_utile, rotation, mode, cle_tri):
    """Place chaque palette le plus près possible de l'avant de la remorque."""
    profil = [0] * largeur_utile  # longueur occupée à chaque pouce de largeur
    plan = []
    for groupe, a, b in sorted(palettes, key=cle_tri, reverse=True):
        orientations = [(a, b), (b, a)] if rotation else [(a, b)]
        possibles = [o for o in orientations if o[0] <= largeur_utile]
        if mode and len(possibles) > 1:
            choisir = min if mode == "etroit" else max
            possibles = [choisir(possibles)]
        meilleur = None
        for w, l in possibles:
            for x in range(largeur_utile - w + 1):
                y = max(profil[x:x + w])
                perte = y * w - sum(profil[x:x + w])
                choix = (y + l, y, perte, x, w, l)
                if meilleur is None or choix < meilleur:
                    meilleur = choix
        fin, y, _, x, w, l = meilleur
        profil[x:x + w] = [fin] * w
        plan.append((groupe, x, y, w, l))
    return max(profil), plan


@st.cache_data
def optimiser(palettes, largeur_utile, rotation):
    """Essaie plusieurs stratégies et garde le chargement le plus court."""
    tris = [
        lambda p: (p[1] * p[2], max(p[1], p[2])),
        lambda p: (max(p[1], p[2]), min(p[1], p[2])),
    ]
    modes = [None, "etroit", "large"] if rotation else [None]
    essais = [placer(palettes, largeur_utile, rotation, m, t) for m in modes for t in tris]
    return min(essais, key=lambda essai: essai[0])


def dessiner(plan, largeur_utile, longueur_utilisee):
    total = max(LONGUEUR_REMORQUE, longueur_utilisee)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1400" '
        f'height="{round(1400 * largeur_utile / total)}" viewBox="0 0 {total} {largeur_utile}">',
        f'<rect width="{total}" height="{largeur_utile}" fill="#eceff3"/>',
    ]
    for groupe, x, y, w, l in plan:
        svg.append(
            f'<rect x="{y}" y="{x}" width="{l}" height="{w}" rx="2" '
            f'fill="{COULEURS[groupe % len(COULEURS)]}" stroke="#1f2937" stroke-width="1"/>'
            f'<text x="{y + l / 2}" y="{x + w / 2}" font-family="sans-serif" '
            f'font-size="{min(16, w / 2, l / 2)}" text-anchor="middle" '
            f'dominant-baseline="central">{groupe + 1}</text>'
        )
    if longueur_utilisee > LONGUEUR_REMORQUE:
        svg.append(
            f'<line x1="{LONGUEUR_REMORQUE}" x2="{LONGUEUR_REMORQUE}" y1="0" '
            f'y2="{largeur_utile}" stroke="#d11" stroke-width="4" stroke-dasharray="8 4"/>'
        )
    return "".join(svg) + "</svg>"


st.title("🚛 Calculateur d'espace remorque")
st.caption("Optimisation du chargement d'une remorque de 53 pieds")

largeur_utile = st.number_input(
    "Largeur intérieure de la remorque (po)", min_value=90, max_value=102,
    key="largeur_utile",
    help="Mesurez l'intérieur de vos remorques.",
)
rotation = st.toggle("Les palettes peuvent être tournées de 90°", key="rotation")

st.subheader("📦 Palettes")
for colonne, (nom, dims) in zip(st.columns(len(FORMATS)), FORMATS.items()):
    colonne.button(f"➕ {nom}", on_click=ajouter_format, args=dims)

edite = st.data_editor(
    st.session_state.base,
    key=f"editeur_{st.session_state.version}",
    num_rows="dynamic",
    hide_index=True,
    column_config={
        c: st.column_config.NumberColumn(c, min_value=1, step=1) for c in COLONNES
    },
)
st.session_state.courant = edite
st.button("🗑️ Effacer", on_click=effacer)

with st.expander("💾 Chargements sauvegardés"):
    st.text_input(
        "Nom du chargement", key="nom_chargement",
        help="Un nom déjà utilisé remplace l'ancien chargement.",
    )
    st.button("Sauvegarder", on_click=sauvegarder)
    noms = sorted(lire_chargements())
    if noms:
        st.selectbox("Chargements existants", noms, key="choix")
        c1, c2 = st.columns(2)
        c1.button("Charger", on_click=charger)
        c2.button("Supprimer", on_click=supprimer)

palettes, refusees, total = [], [], 0
lignes = edite.dropna().astype(int).values.tolist()
total_demande = sum(q for _, _, q in lignes)

if total_demande > MAX_PALETTES:
    st.error(f"Maximum de {MAX_PALETTES} palettes. Réduisez les quantités.")
    st.stop()

formats_vus = {}  # les lignes de même format partagent un numéro et une couleur
for a, b, qte in lignes:
    largeur_min = min(a, b) if rotation else a
    if largeur_min > largeur_utile:
        refusees.append(f"{qte} × ({a} po × {b} po)")
        continue
    groupe = formats_vus.setdefault((a, b), len(formats_vus))
    palettes += [(groupe, a, b)] * qte

if refusees:
    st.error(
        "Trop larges pour la remorque, exclues du calcul : " + ", ".join(refusees)
    )

if not palettes:
    st.info("Ajoutez un format ou remplissez une ligne du tableau.")
    st.stop()

longueur_utilisee, plan = optimiser(tuple(palettes), int(largeur_utile), rotation)
pourcentage = longueur_utilisee / LONGUEUR_REMORQUE * 100

col1, col2 = st.columns(2)
col1.metric("📦 Palettes placées", len(palettes), border=True)
col2.metric("📏 Utilisé", f"{longueur_utilisee / 12:.1f} pi", border=True)
col1.metric(
    "✅ Restant",
    f"{max(0, LONGUEUR_REMORQUE - longueur_utilisee) / 12:.1f} pi",
    border=True,
)
col2.metric("🚛 Occupation", f"{pourcentage:.1f} %", border=True)

if pourcentage > 100:
    exces = (longueur_utilisee - LONGUEUR_REMORQUE) / 12
    st.error(
        f"🚨 Débordement de {exces:.1f} pi. Une seule remorque ne suffit pas "
        f"(environ {math.ceil(pourcentage / 100)} nécessaires)."
    )
elif pourcentage > 90:
    st.error("🔴 Remorque presque pleine")
elif pourcentage > 75:
    st.warning("🟡 Attention : espace limité")
else:
    st.success("🟢 Espace disponible")

st.progress(min(pourcentage / 100, 1.0))

st.subheader("Plan vu de dessus")
st.image(dessiner(plan, int(largeur_utile), longueur_utilisee))
st.caption("Avant de la remorque à gauche, portes à droite.")
for (a, b), groupe in formats_vus.items():
    st.write(f"**{groupe + 1}** : {a} po × {b} po")

nom = st.session_state.nom_chargement.strip()
st.download_button(
    "📄 Télécharger la fiche PDF",
    data=creer_pdf(nom, plan, formats_vus, int(largeur_utile), longueur_utilisee),
    file_name=f"chargement_{date.today():%Y-%m-%d}.pdf",
    mime="application/pdf",
)

st.divider()
st.caption("🚛 Calculateur de chargement remorque 53'. © 2026 Fred Béland, version 2.1")
