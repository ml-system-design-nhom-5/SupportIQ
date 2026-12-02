# Minimal type declarations for joblib.numpy_pickle.NumpyUnpickler.

from typing import IO

class NumpyUnpickler:
    def __init__(
        self,
        filename: str,
        file_handle: IO[bytes],
        ensure_native_byte_order: str,
    ) -> None: ...
    def load(self) -> object: ...
    def find_class(self, module: str, name: str) -> object: ...
