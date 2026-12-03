"""NVIDIA FLARE-side pieces of Onion.

``OnionExecutor`` (generic client script that runs a v6 function from an envelope,
with docker or a local interpreter),
``OnionController`` (generic server workflow), ``OnionRecipe`` and the default bridge
job script. Except for ``executor``/``site``, import these only in the nvflare env.
"""
