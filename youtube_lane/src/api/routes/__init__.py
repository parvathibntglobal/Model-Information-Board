# PORT NOTE (youtube_lane, phase 1): the team's file (commit 0fac27b) imports
# the auth, personas, collections, metrics, speakers, users and videos routers
# eagerly and re-exports them. Nothing in their code imports from this package
# (each module imports its router by full path), so it is left empty here; each
# phase's routers are imported by src/internal_api.py exactly as theirs are.
