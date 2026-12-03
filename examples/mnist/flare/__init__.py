"""Hand-written Flare app for the MNIST example (nvflare environment only).

``bridge_job.py`` + ``client.py`` run a FedAvg job for the v6 → Flare bridge and
satisfy the job-script contract in ``onion/bridge/flare.py``. The bridge's default is
the generic ``onion.flare.job``; this app shows how a custom Flare job can be plugged
in instead (``run_flare_job(..., job_script=...)``). Its sites all read one
``DATA_PATH`` and it returns a single FedAvg'd result.
"""
