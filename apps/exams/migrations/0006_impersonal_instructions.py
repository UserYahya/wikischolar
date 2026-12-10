"""The answer sheet speaks impersonally from now on ("...করতে হবে", "...করা যাবে না").

A design with no instructions of its own already prints the new standard lines. A design that
stored the old standard lines, word for word, gets the new ones here. A line somebody wrote
themselves is not touched."""
from django.db import migrations

REWORDED = {
    "কালো কালির বলপয়েন্ট কলম দিয়ে বৃত্ত সম্পূর্ণ ভরাট করো।":
        "কালো কালির বলপয়েন্ট কলম দিয়ে বৃত্ত সম্পূর্ণ ভরাট করতে হবে।",
    "প্রতিটি প্রশ্নে শুধু একটি বৃত্ত ভরাট করবে; একাধিক ভরাট করলে উত্তরটি বাতিল।":
        "প্রতি প্রশ্নে একটি বৃত্ত ভরাট করতে হবে; একাধিক ভরাট করলে উত্তর বাতিল হবে।",
    "আইডির শেষ ৬টি অঙ্ক ঘরে লিখে নিচের বৃত্ত ভরাট করো।":
        "আইডির শেষ ৬টি অঙ্ক ঘরে লিখে নিচের বৃত্ত ভরাট করতে হবে।",
    "শিট ভাঁজ করবে না; কালো চিহ্নগুলোর ওপর কিছু লিখবে না।":
        "শিট ভাঁজ করা যাবে না; কালো চিহ্নগুলোর ওপর কিছু লেখা যাবে না।",
    "প্রশ্নপত্রের সেট কোড ঘরে লিখে তার বৃত্ত ভরাট করো; সেট ভুল হলে উত্তর মেলানো যাবে না।":
        "সেট কোড ঘরে লিখে তার বৃত্ত ভরাট করতে হবে; সেট ভুল হলে উত্তর মেলানো যাবে না।",
}
FOOTER_OLD, FOOTER_NEW = "এই শিটের ফটোকপি ব্যবহার করবে না", "এই শিটের ফটোকপি ব্যবহার করা যাবে না"


def reword(apps, schema_editor):
    Design = apps.get_model("exams", "SheetDesign")
    for design in Design.objects.all():
        lines = design.instructions.splitlines()
        new_lines = [REWORDED.get(line.strip(), line) for line in lines]
        footer = design.footer.replace(FOOTER_OLD, FOOTER_NEW)
        if new_lines != lines or footer != design.footer:
            design.instructions = "\n".join(new_lines)
            design.footer = footer[:120]
            design.save(update_fields=["instructions", "footer"])


class Migration(migrations.Migration):
    dependencies = [("exams", "0005_attendance_guardian")]
    operations = [migrations.RunPython(reword, migrations.RunPython.noop)]
