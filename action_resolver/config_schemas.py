import importlib

# Схема конфига каждой стратегии: та же, что проверяет StrategyFactory при старте бота.
# Нужна api_server: проверить правку конфига до записи, не поднимая бота.
# Тест сверяет этот список со StrategyFactory.
SCHEMAS = {
    "grid_mtf": "action_resolver.grid_mtf_strategy.grid_mtf_schema:GridMTFSchema",
    "grid_he": "action_resolver.grid_he_strategy.grid_he_schema:GridHESchema",
    "hedge_2": "action_resolver.hedge_2_strategy.hedge_2_schema:Hedge2Schema",
    "hedge_3": "action_resolver.hedge_3_strategy.hedge_3_schema:Hedge3Schema",
    "pyramid": "action_resolver.pyramid_strategy.pyr_schema:PyrSchema",
    "pyramid_2": "action_resolver.pyramid_2_strategy.pyr_schema:PyrSchema",
    "pyramid_max": "action_resolver.pyramid_max_strategy.max_schema:MaxSchema",
    "recovery": "action_resolver.recovery_strategy.recovery_schema:RecoverySchema",
    "orchestrator": "action_resolver.orchestrator_strategy.orchestrator_schema:OrchestratorSchema",
}


# None - такой стратегии нет
def schema_for(strategy: str):
    target = SCHEMAS.get(strategy)
    if target is None:
        return None
    module, name = target.split(":")
    return getattr(importlib.import_module(module), name)
