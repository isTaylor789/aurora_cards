import enum


class CardDifficulty(str, enum.Enum):
    EASY = "Easy"
    MEDIUM = "Medium"
    HARD = "Hard"


class CardType(str, enum.Enum):
    MULTIPLE = "Multiple"
    BOOLEAN = "Boolean"
