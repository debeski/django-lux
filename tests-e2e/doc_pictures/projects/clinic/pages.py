from ..common import Page, urls_for
from .models import Appointment, Doctor, Patient

PAGES = [
    Page(Appointment, 'bi-calendar2-check', ('number', 'patient', 'doctor', 'date', 'time', 'status'),
         ('number', 'patient__name', 'doctor__name'), ('doctor', 'patient')),
    Page(Patient, 'bi-person-heart', ('number', 'name', 'kind', 'born'), ('name', 'number'), ('born',), tab='kind'),
    Page(Doctor, 'bi-hospital', ('number', 'name', 'kind', 'room'), ('name', 'number'), ('room',), tab='kind', order='number'),
]
urlpatterns = urls_for(PAGES, [
    ('bi-calendar2-check', 'home_today', 'appointments', lambda: Appointment.objects.filter(date='2026-11-18').count()),
    ('bi-hourglass-split', 'home_waiting', 'appointments', lambda: Appointment.objects.filter(status='waiting').count()),
    ('bi-person-heart', 'models_patient', 'patients', Patient.objects.count),
    ('bi-hospital', 'models_doctor', 'doctors', Doctor.objects.count),
], lambda: [(visit.patient.name, visit.doctor.name, visit.time)
            for visit in Appointment.objects.filter(date='2026-11-18').select_related('patient', 'doctor').order_by('time', 'number')[:6]])
