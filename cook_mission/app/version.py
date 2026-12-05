"""Version de l'add-on, declaree une fois.

Elle etait repetee dans cinq defauts de parametres, dont l'en-tete `User-Agent` envoye aux
sources : une version oubliee quelque part nous aurait fait nous presenter sous un faux numero.
`config.yaml` doit porter la meme valeur, sinon le Superviseur ne propose pas la mise a jour ;
un test de contrat le verifie.
"""
from __future__ import annotations

VERSION = "0.7.0"
