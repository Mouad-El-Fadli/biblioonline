# BIBLIO — Gestion de bibliothèque numérique (Django + PostgreSQL)

Application web de gestion d'une bibliothèque : catalogue, auteurs, catégories, adhérents, emprunts/retours,
retards, rôles (administrateur / bibliothécaire / visiteur) et import de livres depuis Google Books et Open Library.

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
python manage.py createsuperuser    # crée le compte Administrateur
python manage.py runserver
```

Ouvre http://127.0.0.1:8000

Comptes de démonstration (mot de passe `Biblio@2026`) : `bibliothecaire`, `lecteur1`, `lecteur2`.

## 5. Tests

```bash
python manage.py test
```

Les tests couvrent les rôles et permissions, les règles d'emprunt, le catalogue, les imports et les comptes.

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
| `templates/` | Un document HTML autonome par page, avec sa propre structure et son contenu |

**Rôles et validation des livres** :

- **Visiteur** : consulte le catalogue et gère ses propres emprunts.
- **Bibliothécaire** : ajoute ou importe des livres et consulte les soumissions partagées. Toute nouvelle soumission reste masquée du catalogue jusqu'à sa validation.
- **Administrateur** : dispose de tous les accès, approuve ou refuse les livres, et gère les comptes et leurs rôles depuis l'espace Administration.

Les groupes Bibliothécaire et Lecteur (rôle Visiteur dans l'interface) sont créés automatiquement après `migrate`.
Les administrateurs sont les super-utilisateurs Django. Les livres refusés sont conservés et restent masqués.
Un compte avec un historique d'emprunts est désactivé plutôt que supprimé afin de préserver cet historique.
Les bibliothécaires peuvent saisir librement auteurs et catégories lors d'une soumission. Les PDF (20 Mo maximum) sont stockés hors du répertoire public et accessibles aux visiteurs uniquement après approbation.

**Retards** : un prêt est en retard si `due_date < aujourd'hui` et `return_date` vide
(`Loan.objects.overdue()`). Le statut affiché est calculé en temps réel.

**Import** : recherche → résultats (stockés en session, rien en base) → fiche modifiable →
confirmation → enregistrement local (couverture téléchargée si possible).
Si Google Books échoue ou ne trouve rien, Open Library prend le relais.


Voici les comptes de démonstration prêts à l'emploi (créés par seed_demo.py) :
| Identifiant | Mot de passe | Rôle |
| --- | --- | --- |
| `bibliothecaire` | `Biblio@2026` | Bibliothécaire (Salma Bennani) |
| `lecteur1` | `Biblio@2026` | Visiteur (Youssef El Idrissi) |
| `lecteur2` | `Biblio@2026` | Visiteur (Meryem Alaoui) |
