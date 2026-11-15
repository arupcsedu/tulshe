"""Physical GPU mutex also covers cancellation after logical job termination."""
import os
from ..gpu_device import serial,fenced

def gpu_serial(cancelled=lambda:False,*,synchronize=None):
    return serial(os.getenv('TULSHE_IMAGE_GPU_LOCK'),cancelled=cancelled,synchronize=synchronize)

def device_fenced():return fenced(os.getenv('TULSHE_IMAGE_GPU_LOCK'))
