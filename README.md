# BIBLIO — Gestion de bibliothèque numérique (Django + PostgreSQL)

Application web de gestion d'une bibliothèque : catalogue, auteurs, catégories, adhérents, emprunts/retours,
retards, rôles (bibliothécaire / lecteur) et import de livres depuis Google Books et Open Library.

## 1. Installation

```bash
python -m venv venv
venv\Scripts\activate            # Windows   (Mac/Linux : source venv/bin/activate)
pip install -r requirements.txt
```

## 2. Base PostgreSQL

Dans `psql` (utilisateur postgres) :

```sql
CREATE DATABASE biblio_db;
CREATE USER biblio_user WITH PASSWORD 'ton_mot_de_passe';
GRANT ALL PRIVILEGES ON DATABASE biblio_db TO biblio_user;
\c biblio_db
GRANT ALL ON SCHEMA public TO biblio_user;
ALTER DATABASE biblio_db OWNER TO biblio_user;
```

## 3. Configuration

Copie `.env.example` en `.env` et remplis `SECRET_KEY` et `DB_PASSWORD`
(le `.env` est ignoré par Git : aucun mot de passe dans le code).

## 4. Lancement

```bash
python manage.py migrate            # crée les tables + les groupes Bibliothécaire / Lecteur
python manage.py seed_demo          # (facultatif) données de démonstration
python manage.py createsuperuser    # un superutilisateur est automatiquement bibliothécaire
python manage.py runserver
```

Ouvre http://127.0.0.1:8000

Comptes de démonstration (mot de passe `Biblio@2026`) : `bibliothecaire`, `lecteur1`, `lecteur2`.

## 5. Tests

```bash
python manage.py test
```

40 tests : règles d'emprunt, retards, permissions, catalogue/pagination, import et doublons, comptes.

## 6. Architecture (à expliquer à l'oral)

| Élément | Rôle |
|---|---|
| `accounts/` | inscription, connexion, profil, rôles (groupes Django), gestion des adhérents |
| `library/models.py` | Author, Category, Book, Loan (+ contraintes et index) |
| `library/services/google_books.py` | appels HTTP à Google Books (timeouts, erreurs) |
| `library/services/open_library.py` | appels HTTP à Open Library |
| `library/services/book_importer.py` | normalisation, doublons (ISBN puis titre+auteur), enregistrement |
| `library/services/loans.py` | règles d'emprunt/retour dans des transactions (`select_for_update`) |
| `library/views.py` | vues : catalogue, tableaux de bord, CRUD, emprunts, importateur |
| `templates/` | `base.html` (sidebar), pages et composants réutilisables (`partials/`) |

**Rôles** : deux groupes créés automatiquement après `migrate` (signal `post_migrate`).
`librarian_required` / `LibrarianRequiredMixin` protègent les pages de gestion (erreur 403 pour un lecteur).

**Retards** : un prêt est en retard si `due_date < aujourd'hui` et `return_date` vide
(`Loan.objects.overdue()`). Le statut affiché est calculé en temps réel.

**Import** : recherche → résultats (stockés en session, rien en base) → fiche modifiable →
confirmation → enregistrement local (couverture téléchargée si possible).
Si Google Books échoue ou ne trouve rien, Open Library prend le relais.


Voici les comptes de démonstration prêts à l'emploi (créés par seed_demo.py) :
| Identifiant | Mot de passe | Rôle |
| --- | --- | --- |
| `bibliothecaire` | `Biblio@2026` | Bibliothécaire (Salma Bennani) |
| `lecteur1` | `Biblio@2026` | Lecteur (Youssef El Idrissi) |
| `lecteur2` | `Biblio@2026` | Lecteur (Meryem Alaoui) |
