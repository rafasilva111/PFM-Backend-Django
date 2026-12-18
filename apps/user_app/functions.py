from .constants import NORMAL_WEIGHT_BMI_LOWER_LIMIT,NORMAL_WEIGHT_BMI_UPPER_LIMIT

def calculate_bmi(weight_kg, height_cm):
    height_m_squared = (height_cm/100)** 2
    bmi = weight_kg / height_m_squared
    return  round(bmi, 2),round(height_m_squared * NORMAL_WEIGHT_BMI_LOWER_LIMIT, 2),round(height_m_squared * NORMAL_WEIGHT_BMI_UPPER_LIMIT, 2) 




"""

    Fitness report: the options offered when a user creates a nutrition goal

"""

# Energy stored in 1 kg of body weight; 7700 kcal / 7 days = 1100 kcal a day for 1 kg a week.
KCAL_PER_KG_BODY_WEIGHT = 7700
# Below these daily intakes a diet needs medical supervision, so such options are not offered.
MINIMUM_DAILY_CALORIES = {"M": 1500, "F": 1200}
# Protein in grams per kg of body weight: the adult RDA up to the usual target for active people.
PROTEIN_G_PER_KG = (0.8, 1.6)
# Share of daily calories.
FAT_SHARE = (0.20, 0.30)
SATURATED_FAT_SHARES = {"saturated_fat_ten": 0.10, "saturated_fat_seven": 0.07}
CARBOHYDRATE_SHARES = {"forty_perc": 0.40, "fifty_perc": 0.50, "sixty_five_perc": 0.65, "seventy_five_perc": 0.75}
KCAL_PER_G_FAT = 9
KCAL_PER_G_CARBOHYDRATE = 4
# Weekly weight change of each option, in kg.
WEEKLY_CHANGES = {"plus": 1.0, "plus_half": 0.5, "maintain": 0.0, "minus_half": -0.5, "minus": -1.0}


class MissingBiodataError(ValueError):
    """The user's profile lacks what the report needs (weight, height, sex, birth date, activity level)."""


def basal_metabolic_rate(weight_kg, height_cm, age, sex):
    """Mifflin-St Jeor equation, in kcal a day."""
    return 10 * weight_kg + 6.25 * height_cm - 5 * age + (5 if sex == "M" else -161)


def macros_for(calories):
    """Fat and carbohydrate targets, in grams a day, for a daily calorie intake."""
    return {
        "fat": {
            "fat_twenty_thirty": {
                "lower_limit": round(calories * FAT_SHARE[0] / KCAL_PER_G_FAT, 1),
                "upper_limit": round(calories * FAT_SHARE[1] / KCAL_PER_G_FAT, 1),
            },
            **{key: round(calories * share / KCAL_PER_G_FAT, 1) for key, share in SATURATED_FAT_SHARES.items()},
        },
        "carbohydrates": {
            **{key: round(calories * share / KCAL_PER_G_CARBOHYDRATE, 1) for key, share in CARBOHYDRATE_SHARES.items()},
            # Reserved for a single recommended amount; the app then shows only that option.
            "only_option": None,
        },
    }


def fitness_report(user):
    """
    Daily calorie and macro targets for keeping, gaining or losing 0.5 or 1 kg a week.

    An option whose intake would fall below the safe minimum has "calories": None (the app disables it);
    its macros are then given for the minimum intake. Raises MissingBiodataError when the profile is incomplete.
    """
    missing = [
        name for name, value in (
            ("weight", user.weight), ("height", user.height), ("sex", user.sex), ("birth date", user.birth_date),
        ) if value in (None, -1, "")
    ]
    if user.activity_level in (None, "", user.ActivityLevel.NOTHING):
        missing.append("activity level")
    if missing:
        raise MissingBiodataError("Complete your profile first: " + ", ".join(missing) + ".")

    bmr = basal_metabolic_rate(user.weight, user.height, user.age, user.sex)
    maintenance = bmr * float(user.activity_level)
    minimum = MINIMUM_DAILY_CALORIES[user.sex]

    _, ideal_lower, ideal_upper = calculate_bmi(user.weight, user.height)
    report = {
        "ideal_weight": {"lower_limit": ideal_lower, "upper_limit": ideal_upper},
        "protein": {
            "lower_limit": round(user.weight * PROTEIN_G_PER_KG[0], 1),
            "upper_limit": round(user.weight * PROTEIN_G_PER_KG[1], 1),
        },
    }
    for option, kg_per_week in WEEKLY_CHANGES.items():
        calories = round(maintenance + kg_per_week * KCAL_PER_KG_BODY_WEIGHT / 7)
        is_safe = calories >= minimum
        report[option] = {
            # A string: the app reads it as text and converts it.
            "calories": str(calories) if is_safe else None,
            **macros_for(calories if is_safe else minimum),
        }
    return report
