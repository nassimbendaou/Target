# Audit API, MCP et connecteurs

État vérifié sur `76bdbd7` (fusion de la PR #14). Ce document décrit l'existant et les ajouts recommandés, pas des fonctionnalités déjà livrées.

## Ce qui existe

| Fonction                                               | API de l’interface (session Keycloak)                                                        | Interface machine REST / MCP                                                                            |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| Catalogue : modèles, playbooks et inventaire approuvés | `GET /api/catalog`                                                                           | Pas de catalogue                                                                                        |
| Jobs, résultat et chronologie                          | `GET /api/jobs` (100 derniers), `GET /api/jobs/{id}` ; logs et métadonnées inclus            | Compteurs agrégés uniquement ; pas de job individuel, de log ou d’acteur                                |
| Lancer / annuler                                       | Opérateur ou admin : `POST /api/jobs` et `POST /api/jobs/{id}/cancel`                        | Non                                                                                                     |
| Modèles personnalisés                                  | Admin : `POST /api/templates`, `PUT /api/templates/{id}`, `POST /api/templates/{id}/archive` | Non                                                                                                     |
| Planification                                          | `GET /api/schedules` ; admin : création, modification et actions `pause`, `resume`, `remove` | Non                                                                                                     |
| Filtrage, triage, comparaison, regroupements           | Calcul dans le navigateur à partir des réponses ci-dessus ; pas de route dédiée              | Non                                                                                                     |
| Monitoring                                             | Tableau de bord calculé sur l’historique chargé                                              | `GET /api/integrations/v1/status`, `GET /metrics`, MCP `target_job_status` : agrégats sur toute la base |

Les routes de lecture de l’interface sont accessibles au rôle Viewer ; les écritures exigent une session, une origine locale et le jeton CSRF, en plus du rôle pertinent. Le jeton de monitoring est distinct et ne donne aucun de ces droits. REST et Prometheus sont lus par le consommateur ; Zabbix, via un HTTP agent, lit le même JSON REST. MCP est un serveur **stdio local** appelé par un client et relaie une seule lecture à l’API locale. Target n’importe pas de données externes, n’héberge pas de serveur MCP HTTP et ne lance pas de job sur alerte. Les intégrations sont désactivées par défaut. Voir [configuration des intégrations](INTEGRATIONS.md).

Sources dans le dépôt : [routes et contrôles](../backend/api.py), [rôles](../backend/auth.py), [historique SQLite](../backend/storage.py), [statut et métriques](../backend/monitoring.py), [MCP](../backend/monitoring_mcp.py), [tableau de bord](../frontend/app.js), [triage](../frontend/triage.js) et [comparaison](../frontend/comparison.js).

## Ordre recommandé

- [ ] **P0. Définir un contrat REST machine versionné avec [OpenAPI](https://spec.openapis.org/oas/v3.2.1.html)** : séparer le jeton de monitoring des identités de service, avec portée minimale, rotation et révocation. Documenter les réponses, erreurs et limites. Pas de partage de cookie Keycloak avec un connecteur.
- [ ] **P1. Rendre l’historique et le diagnostic utilisables sans ouvrir l’UI** : liste de runs paginée, filtres par statut et date, détail réduit et résumé d’échec déterministe, puis comparaison entre deux exécutions. Définir des champs de sortie explicites, sans stdout/stderr, identité, secret, variables, chemins ou détail d’hôte.
- [ ] **P1. Rendre le catalogue et les échéances consultables** : modèles approuvés et synthèse des planifications, dont état, prochaine échéance et dernier résultat. IDs et libellés nécessaires seulement, pas d’inventaire d’hôtes ni de configuration sous-jacente.
- [ ] **P2. Offrir la parité MCP sur ces lectures** : utiliser les mêmes règles et projections REST, avec entrées structurées et bornées. Garder les sorties sans logs ni secrets. Fournir des exemples Prometheus/Zabbix et des checks de contrat, puis tester en conditions réelles dans chaque environnement.
- [ ] **P2. Clarifier les événements de monitoring** : compteurs de base distincts des événements récents (échec, timeout, échéance ignorée), afin qu’une purge ou un remplacement de base ne soit pas pris pour un changement d’exploitation. Pas de labels par run ou utilisateur.

Critères de sortie : refus explicites sans autorisation ou portée appropriée, défense contre l’accès croisé, pagination bornée, aucune donnée sensible dans les réponses et le journal de service, tests de parité REST/MCP et monitoring existant inchangé. L’opérateur et l’administrateur restent des rôles de l’interface ; pas d’écriture machine, d’exécution générique, de connecteur sortant arbitraire ou de déclenchement automatique par alerte dans ce lot.

## Choisir le bon connecteur

- **Grafana** : visualiser les métriques collectées par Prometheus, sans donner à Grafana un accès direct à Target.
- **Zabbix** : lire le statut via l’agent HTTP et créer des items dépendants en lecture seule.
- **Notifications sortantes (option future)** : étudier un canal distinct, activé explicitement et limité aux résumés d’événements. Un destinataire ne pourrait ni déclencher ni modifier un job.

**Décision pour le premier lot :** garder dans l’interface les mutations opérateur et administrateur (lancer ou annuler un run local approuvé, gérer les modèles et les planifications). Toute ouverture externe demanderait une conception et une autorisation séparées pour chaque action, sans réutiliser un identifiant de monitoring ou de lecture.
