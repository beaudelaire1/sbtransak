# Tests

```powershell
pytest                      # toute la suite, sur PostgreSQL
pytest apps/core            # un module
pytest tests/architecture   # frontières et règles d'architecture
lint-imports                # contrat de couches
```

| Niveau | Où | Exemples |
|---|---|---|
| Domaine | `apps/*/tests` sans base | Arrondi au centime par ligne, date métier après 21 h à Cayenne |
| Cas d'usage | `apps/*/tests` | Audit et outbox dans la même transaction, annulation complète, permissions |
| Garde-fous PostgreSQL | `apps/core/tests` | Audit en ajout seul (trigger), séquence sans trou après annulation |
| Vues et htmx | `apps/storefront`, `apps/backoffice`, `apps/identity` | 401 + `HX-Redirect`, 422 en fragment, 429, CSP stricte, visibilité des demandes par rôle |
| Architecture | `tests/architecture` | Façades `api.py` seules, graphe §4.2, aucun récepteur de signal hors `core`, aucun `float`, `status` modifié seulement par `transition_to()` |

Les tests de concurrence (dernière pièce, numérotation sous charge) et les parcours Playwright
arrivent avec les lots 2 à 4.
