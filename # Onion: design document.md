# Onion: design document

## Where we stand:
- Some very rudimentary proof-of-concept; can launch a (simulated) flare job on a (simulated) vantage6 node
- a lot is hardcoded, and/or very specific to the one experiment I'm currently running

## Goals
have the interface with a user's code be as minimal as possible:
    - this interface is going to be different depending on the top-level framework
    - create more of a 'package' instead of a singular PoC experiment
    - need to detect somehow what the underlying framework is

## Major TODOs
### Vantage6 (as top package)
- extend the AlgorithmClient class, reimplement the task.create() function
- this way, we can use the "input_" argument to read what the user's code would be, and we can put the adapter in between to route it to a different framework

### Flare
- launch_job: now uses fedAvgRecipe, ideally this is a more barebones recipe
- If we launch a central on the servernode (from a V6 node), then the flare application shouldn't have to run an averaging either? 
- train script needs to be a file, whereas vantage6 uses 


### General
- mapping of clients
- detecting the underlying framework
- figure out where the averaging is supposed to happen: upper level or lower level