from .base import Analyzer, AnalyzerInfo, Registry
from .generic import GenericAnalyzer
from .go import GoAnalyzer
from .java import JavaAnalyzer
from .javascript import JavaScriptAnalyzer
from .light import LightAnalyzer
from .python import PythonAnalyzer


def default_registry() -> Registry:
    r = Registry()
    r.register(PythonAnalyzer())
    r.register(JavaScriptAnalyzer())
    r.register(GoAnalyzer())
    r.register(JavaAnalyzer())
    r.register(LightAnalyzer())
    r.register(GenericAnalyzer())
    return r


__all__ = ["Analyzer", "AnalyzerInfo", "Registry", "default_registry"]
