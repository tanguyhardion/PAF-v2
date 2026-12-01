# Compte-rendu — Point projet AI Data Watch

**Date :** 27 novembre 2026
**Objet :** revue de l'application de veille (news), prochaines étapes avant démo et déploiement
**Personnes citées :** Nico, Cédric, Mathis, Justine

---

## 1. État de l'application

Démo de la version actuelle, qui constitue une bonne base fonctionnelle :

- **Séparation admin / utilisateur** (nouveauté depuis la dernière fois) : l'utilisateur ne voit que le feed ; l'admin peut lancer le script, gérer les sources et valider les contenus.
- **Feed** : articles récupérés depuis les sources définies par l'équipe, analysés et scorés par l'IA, triés par score.
- **Sources** : modifiables depuis l'interface admin (ajout / suppression, bouton de test). Aujourd'hui stockées dans un fichier YAML ; à passer en base de données en cas de déploiement.
- **Limites observées** : certains flux peuvent tomber d'un jour à l'autre ; la plupart des flux RSS fonctionnent, mais certains sites bloquent les bots.
- **Overview** (nouveauté) : un LLM résume en une page l'ensemble des articles récents, regroupés par thème, avec des liens entre articles et vers les sources.
- **Run / monitoring** : exécution planifiée (actuellement une fois par jour), lancement manuel possible par l'admin.
- **Prospect** (nouveauté) : module qui analyse les news liées à des clients paramétrés et propose des pistes de projets. Idée reprise de Mathis (développée initialement pour Cédric) — voir point 4.

## 2. Retours et évolutions demandées

**Supprimer l'étape de validation manuelle par l'admin**
Tous les articles collectés vont directement dans le feed. La sélection s'affine automatiquement grâce aux interactions des utilisateurs plutôt qu'à une revue manuelle.

**Feedback utilisateur pour affiner le scoring**
- Like / dislike simple (pas de notation sur plusieurs niveaux, peu utilisée en pratique).
- Mesure du click-through (l'article a-t-il été ouvert ou non).
- Objectif : l'outil apprend ce que l'équipe lit et met en avant les articles les plus pertinents, sans rien supprimer.

**Transformer « Review » en fonctionnalité collaborative**
- Flags simples sur les articles (positif / négatif).
- Flags « next step » : par exemple « intéressé pour écrire un article sur ce sujet », « sujet à creuser », « j'ai une info là-dessus ».
- Les commentaires libres sont possibles, mais la priorité est la simplicité.

**Métadonnée « pays »**
- Taguer chaque article par pays, idéalement à partir de son contenu, sinon à partir du pays de publication.
- Granularité selon le niveau de confiance de l'IA : pays → zone / continent → « global ».
- Intérêt : filtrage plus efficace, en lien avec l'objectif de mieux couvrir les sujets européens.
- Mise en œuvre laissée au choix de l'équipe de développement.

**Générateur de newsletter (« campaign generator »)**
- Génère une newsletter à partir des articles les plus lus ou ayant le plus d'interactions sur la période (semaine ou mois).
- Format court : top 3 à 5 par défaut, plus 2 ou 3 articles ajoutés manuellement au maximum, choisis parmi ceux de la période.
- Possibilité de retirer un article de la sélection automatique.
- Envoi par e-mail avec lien vers l'application.

**Pistes pour plus tard (non prioritaires)**
- Déploiement par équipe sur l'intranet, avec un admin par équipe et des feeds spécifiques.
- Raccourci pour partager un article par e-mail à l'équipe.
- Classement des articles les plus populaires des mois précédents (utile après une absence).
- Digest pour des clients ou pour l'interne.

## 3. Démarche et prochaines étapes

Garder une approche simple et ne pas aller trop loin dans le déploiement tant que le POC n'est pas validé. Trois étapes :

1. **Démo interne à l'équipe** pour collecter du feedback. Présenter l'outil d'un point de vue utilisateur et guider les retours avec des exemples concrets : qu'est-ce qui donnerait envie de l'utiliser régulièrement ?
2. **Présentation aux personnes qui ont porté l'idée**, associés inclus, avec une version 1 consolidée et des cas d'usage pour le reste de la firme.
3. **Une fois l'approbation obtenue, contact avec l'IT** pour l'intégration et le déploiement (prévu en 2027).

**Point d'attention IT :** l'IT réagit mal quand des initiatives sont lancées sans eux (précédent récent avec la Digital Factory). Les questions d'intégration et de déploiement sont donc reportées après la démo ; le sujet sera amené avec soin, en passant par les bons interlocuteurs. La solution sera hébergée à l'extérieur (cloud), et non sur le réseau interne.

**Pour faciliter la démo :** produire une version consultable sans environnement de développement, par exemple une page HTML.

## 4. Module Prospect et vision « toolbox »

- L'idée du module Prospect vient de Mathis, qui avait donné son accord pour qu'elle soit reprise. Il faut le **créditer et l'inclure** dans l'initiative, ainsi que Cédric, pour éviter tout conflit entre équipes.
- **Vision proposée :** une toolbox modulaire commune aux deux équipes, nommée provisoirement « AI, Data & Intelligent Automation Toolbox ». Chaque outil interne y deviendrait un module : *News Watch*, *Prospect Watch*, etc.
- **Répartition :** notre équipe se concentre sur le module News ; Mathis pourrait travailler sur le module Prospect.
- **Décision :** le module Prospect est **masqué** dans la démo tant que la discussion avec Nico et Cédric n'a pas eu lieu.
- **Risques soulevés :**
  - si l'outil a du succès, il pourrait être repris par la Digital Factory, et l'équipe ne serait plus maître du développement ;
  - une toolbox par équipe pourrait aller à l'encontre de la volonté de rationaliser les applications. La façon de la présenter devra être soignée.

## 5. Planning

| Échéance | Quoi |
|---|---|
| Dans 1 semaine | Point d'avancement : où en est le développement, est-on prêt pour une démo ? |
| Avant la démo équipe | Si possible, démo à Nico et Cédric (sur Teams) |
| **11 décembre (matin)** ou **17 décembre (soir)** | Démo à l'équipe, format petit-déjeuner ou get-together, avec collecte de feedback. Les développeurs présentent. |
| Janvier 2027 | Un membre de l'équipe sera à Singapour (environ 3 semaines) ; pendant ce temps, avancer sur les démarches admin et IT et sur l'intégration avec Mathis. |
| Après janvier | Intégration et déploiement avec l'IT, ciblage d'un budget. |

**Contraintes :** l'équipe a d'autres livrables en parallèle (une livraison lundi prochain). Le 18 décembre est à éviter.

## 6. Actions

| Action | Responsable |
|---|---|
| Supprimer la validation admin, ajouter like / dislike et suivi du click-through | Équipe dev |
| Ajouter la métadonnée pays (avec règle selon le niveau de confiance) | Équipe dev |
| Transformer Review en flags collaboratifs | Équipe dev |
| Construire le générateur de newsletter (top 3 à 5 + ajouts manuels) | Équipe dev |
| Masquer le module Prospect ; préparer une version démo facile à partager | Équipe dev |
| Si possible, préparer la structure modulaire (toolbox) | Équipe dev |
| Discuter avec Nico (et Cédric) de l'inclusion de Mathis et du module Prospect | Manager |
| Organiser et réserver le créneau de démo avec Justine | Manager |
| Planifier le point d'avancement dans une semaine | Tous |

## 7. Liste des modifications à apporter à l'application

### À faire avant la démo du 11 / 17 décembre

**Feed et review**
1. Supprimer l'étape de validation admin : tous les articles collectés vont directement dans le feed.
2. Ajouter un like / dislike sur chaque article.
3. Mesurer le click-through : enregistrer si l'article a été ouvert.
4. Intégrer les likes et le click-through dans le scoring, pour que l'IA affine la mise en avant des articles sans rien supprimer.
5. Remplacer la page « Review » par des flags collaboratifs sur les articles :
   - positif / négatif ;
   - « next step » : intéressé pour écrire un article, sujet à creuser, j'ai une info, etc.

**Métadonnées**
6. Ajouter un tag pays à chaque article :
   - détecté d'abord à partir du contenu de l'article, sinon à partir du pays de publication ;
   - précision selon le niveau de confiance : pays → zone / continent → « global » ;
   - ajouter un filtre par pays dans le feed (par exemple via les catégories existantes).

**Newsletter**
7. Créer un générateur de newsletter (« campaign generator ») :
   - sélection automatique du top 3 à 5 des articles les plus lus ou ayant le plus d'interactions sur la période (semaine ou mois) ;
   - ajout manuel de 2 ou 3 articles au maximum, recherchés parmi les articles de la période ;
   - possibilité de retirer un article de la sélection automatique ;
   - génération d'un digest envoyé par e-mail, avec lien vers l'application.

**Démo**
8. Masquer le module Prospect.
9. Produire une version de démo consultable sans VS Code ni environnement de dev (par exemple une page HTML ou un déploiement simple).

### Si le temps le permet

10. Préparer une structure modulaire (« toolbox ») : la partie News devient un module, et d'autres outils (dont Prospect) pourront être ajoutés plus tard comme modules séparés.

### Plus tard (après validation, en vue du déploiement)

11. Remplacer le fichier YAML des sources par une base de données.
12. Fiabiliser la récupération des flux : gérer les flux qui tombent et les sites qui bloquent les bots.
13. Gérer la fréquence d'exécution automatique en production.
14. Déployer par équipe : admins par équipe, feeds et sources spécifiques, pages par sujet.
15. Ajouter un raccourci pour envoyer un article par e-mail à l'équipe.
16. Ajouter un classement des articles les plus populaires des mois précédents.
17. Ajouter des commentaires libres sur les articles.
