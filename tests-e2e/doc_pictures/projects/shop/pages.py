from ..common import Page, urls_for
from .models import Customer, Order, Product

PAGES = [
    Page(Order, 'bi-bag', ('number', 'customer', 'product', 'quantity', 'total', 'date', 'status'),
         ('number', 'customer__name', 'product__name'), ('customer', 'product')),
    Page(Product, 'bi-box-seam', ('code', 'name', 'maker', 'price', 'stock', 'status'),
         ('name', 'code', 'maker'), ('maker',), order='code'),
    Page(Customer, 'bi-person-vcard', ('number', 'name', 'kind', 'city', 'email'),
         ('name', 'number', 'city'), ('city',), tab='kind'),
]
urlpatterns = urls_for(PAGES, [
    ('bi-bag', 'models_order', 'orders', Order.objects.count),
    ('bi-truck', 'home_packed', 'orders', lambda: Order.objects.filter(status='packed').count()),
    ('bi-box-seam', 'models_product', 'products', Product.objects.count),
    ('bi-exclamation-triangle', 'home_low', 'products', lambda: Product.objects.exclude(status='available').count()),
], lambda: [(order.number, f'{order.customer.name} · {order.product.name}', order.total)
            for order in Order.objects.filter(status='packed').select_related('customer', 'product').order_by('-number')[:6]])
