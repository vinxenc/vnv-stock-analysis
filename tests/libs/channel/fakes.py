from libs.channel import Channel, ChannelError


class Fake(Channel):
    def __init__(self, name: str, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        if self.fail:
            raise ChannelError("down")
        self.sent.append(text)
