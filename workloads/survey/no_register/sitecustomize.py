"""Put this directory on PYTHONPATH to make fastsafetensors read without registering GPU buffers.

Changes only the default of copy_files_to_device(use_buf_register=...) from True to False, in every Python
process that inherits PYTHONPATH (vLLM's engine-core subprocess included). Used to measure what the
default registration costs; vLLM itself has no setting for it.
"""
import functools

try:
    from fastsafetensors import loader as _loader

    _orig = _loader.BaseSafeTensorsFileLoader.copy_files_to_device

    @functools.wraps(_orig)
    def _copy_files_to_device(self, *args, use_buf_register=False, **kwargs):
        return _orig(self, *args, use_buf_register=use_buf_register, **kwargs)

    _loader.BaseSafeTensorsFileLoader.copy_files_to_device = _copy_files_to_device
except Exception:  # fastsafetensors not installed in this environment
    pass
