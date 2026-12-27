from ..common import Page, urls_for
from .models import Course, Student

PAGES = [
    Page(Course, 'bi-translate', ('number', 'name', 'teacher', 'seats', 'starts', 'status'), ('name', 'number', 'teacher'), ('teacher',)),
    Page(Student, 'bi-mortarboard', ('number', 'name', 'course', 'joined', 'status'), ('name', 'number'), ('course',)),
]
urlpatterns = urls_for(PAGES, [
    ('bi-translate', 'models_course', 'courses', Course.objects.count),
    ('bi-door-open', 'home_open', 'courses', lambda: Course.objects.filter(status='open').count()),
    ('bi-mortarboard', 'models_student', 'students', Student.objects.count),
    ('bi-hourglass-split', 'home_pending', 'students', lambda: Student.objects.filter(status='pending').count()),
], lambda: [(course.name, course.teacher, course.starts.isoformat()) for course in Course.objects.filter(status='open').order_by('starts')[:6]])
