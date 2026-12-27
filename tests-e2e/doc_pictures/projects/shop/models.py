from django.db import models

from dlux.models import ScopedModel


class Product(ScopedModel):
    STATUSES = [('available', 'In stock'), ('low', 'Running low'), ('out', 'Sold out')]

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    maker = models.CharField(max_length=120)
    price = models.DecimalField(max_digits=9, decimal_places=2)
    stock = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=STATUSES, default='available')

    def __str__(self):
        return self.name


class Customer(ScopedModel):
    KINDS = [('retail', 'Retail'), ('trade', 'Trade')]

    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KINDS, default='retail')
    city = models.CharField(max_length=80)
    email = models.EmailField(blank=True)

    def __str__(self):
        return self.name


class Order(ScopedModel):
    STATUSES = [('draft', 'Draft'), ('paid', 'Paid'), ('packed', 'Packed'), ('delivered', 'Delivered'), ('cancelled', 'Cancelled')]

    number = models.CharField(max_length=20)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveSmallIntegerField(default=1)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    date = models.DateField()
    status = models.CharField(max_length=10, choices=STATUSES, default='draft')

    def __str__(self):
        return self.number
