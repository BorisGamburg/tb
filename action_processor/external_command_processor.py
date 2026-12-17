from action_processor.action import Action, ActionCommand
from action_processor.action_service import ActionService
from action_processor.level_welder import LevelWelder
from action_processor.process_result import ProcessResult
from action_processor.review_marker import ReviewMarker


class ExternalCommandProcessor:

    def __init__(
        self,
        symbol: str,
        side: str,
        action_service: ActionService,
        level_welder: LevelWelder,
        review_marker: ReviewMarker,
        logger,
    ):
        self.symbol = symbol
        self.side = side
        self.action_service = action_service
        self.level_welder = level_welder
        self.review_marker = review_marker
        self.logger = logger

    def process(
        self,
        process_result: ProcessResult,
    ):
        if not process_result.external_command:
            return process_result

        command = process_result.external_command.get("command")

        if command == "CLOSE_POSITION":
            action_command = ActionCommand(
                action=Action.CLOSE_POSITION,
                symbol=self.symbol,
                side=self.side,
            )

            process_result.action_command = action_command            

            exec_result = self.action_service.process_action(
                action_command=action_command,
            )

            process_result.action_command = exec_result.action_command
            process_result.price = exec_result.price
            process_result.qty = exec_result.qty
            process_result.fee = exec_result.fee
            process_result.executed = exec_result.executed

            return process_result

        if command == "MERGE_LEVELS":
            reply = self.level_welder.weld(
                process_result.external_command.get("entries")
            )
            process_result.executed = reply["ok"]
            process_result.reply = reply
            return process_result

        if command == "MARK_REVIEWED":
            # Не торговое действие: executed не ставим, иначе бот начал бы
            # новую итерацию и печатал отчет по стеку
            process_result.reply = self.review_marker.mark()
            return process_result

        self.logger.error(
            f"Неизвестная внешняя команда: {command}"
        )

        process_result.reply = {
            "ok": False,
            "error": f"неизвестная команда: {command}",
        }
        return process_result
