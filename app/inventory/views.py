from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.db.models import Count, F, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    UpdateView,
)

from .forms import CategoryForm, ProductForm, StockMovementForm, SupplierForm
from .models import Category, Product, Supplier
from .services import record_movement


# --------------------------------------------------------------------------------------
# Shared behaviour
# --------------------------------------------------------------------------------------
class ObjectLabelMixin:
    """Expose the model's verbose name and its list URL to the generic templates."""

    list_url_name: str = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object_label"] = self.model._meta.verbose_name
        context["cancel_url"] = reverse(self.list_url_name)
        return context


class ProtectedDeleteMixin:
    """Refuse to delete rows that other rows still reference, and say which ones."""

    template_name = "inventory/confirm_delete.html"

    def form_valid(self, form):
        label = str(self.object)
        try:
            self.object.delete()
        except ProtectedError as exc:
            blockers = sorted({str(obj) for obj in exc.protected_objects})
            context = self.get_context_data(form=form, blockers=blockers)
            return self.render_to_response(context, status=409)
        messages.success(self.request, f"Deleted “{label}”.")
        return redirect(self.get_success_url())


# --------------------------------------------------------------------------------------
# Categories
# --------------------------------------------------------------------------------------
class CategoryListView(LoginRequiredMixin, ListView):
    model = Category
    template_name = "inventory/category_list.html"

    def get_queryset(self):
        return Category.objects.annotate(product_count=Count("products"))


class CategoryCreateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, CreateView):
    model = Category
    form_class = CategoryForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:category_list"
    success_url = reverse_lazy("inventory:category_list")
    success_message = "Saved category “%(name)s”."


class CategoryUpdateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, UpdateView):
    model = Category
    form_class = CategoryForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:category_list"
    success_url = reverse_lazy("inventory:category_list")
    success_message = "Saved category “%(name)s”."


class CategoryDeleteView(LoginRequiredMixin, ObjectLabelMixin, ProtectedDeleteMixin, DeleteView):
    model = Category
    list_url_name = "inventory:category_list"
    success_url = reverse_lazy("inventory:category_list")


# --------------------------------------------------------------------------------------
# Suppliers
# --------------------------------------------------------------------------------------
class SupplierListView(LoginRequiredMixin, ListView):
    model = Supplier
    template_name = "inventory/supplier_list.html"

    def get_queryset(self):
        return Supplier.objects.annotate(product_count=Count("products"))


class SupplierCreateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, CreateView):
    model = Supplier
    form_class = SupplierForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:supplier_list"
    success_url = reverse_lazy("inventory:supplier_list")
    success_message = "Saved supplier “%(name)s”."


class SupplierUpdateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, UpdateView):
    model = Supplier
    form_class = SupplierForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:supplier_list"
    success_url = reverse_lazy("inventory:supplier_list")
    success_message = "Saved supplier “%(name)s”."


class SupplierDeleteView(LoginRequiredMixin, ObjectLabelMixin, ProtectedDeleteMixin, DeleteView):
    model = Supplier
    list_url_name = "inventory:supplier_list"
    success_url = reverse_lazy("inventory:supplier_list")


# --------------------------------------------------------------------------------------
# Products
# --------------------------------------------------------------------------------------
class ProductListView(LoginRequiredMixin, ListView):
    model = Product
    template_name = "inventory/product_list.html"

    def get_queryset(self):
        queryset = Product.objects.select_related("category", "supplier")
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(Q(sku__icontains=query) | Q(name__icontains=query))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["query"] = self.request.GET.get("q", "")
        return context


class ProductDetailView(LoginRequiredMixin, DetailView):
    model = Product
    template_name = "inventory/product_detail.html"

    def get_queryset(self):
        return Product.objects.select_related("category", "supplier")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["movements"] = self.object.movements.select_related("created_by")[:100]
        return context


class ProductCreateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:product_list"
    success_message = "Saved product “%(name)s”."


class ProductUpdateView(LoginRequiredMixin, ObjectLabelMixin, SuccessMessageMixin, UpdateView):
    model = Product
    form_class = ProductForm
    template_name = "inventory/form.html"
    list_url_name = "inventory:product_list"
    success_message = "Saved product “%(name)s”."


class ProductDeleteView(LoginRequiredMixin, ObjectLabelMixin, ProtectedDeleteMixin, DeleteView):
    model = Product
    list_url_name = "inventory:product_list"
    success_url = reverse_lazy("inventory:product_list")


class LowStockView(LoginRequiredMixin, ListView):
    """Products at or below their reorder level, largest shortfall first."""

    template_name = "inventory/low_stock.html"
    context_object_name = "products"

    def get_queryset(self):
        return (
            Product.objects.select_related("supplier")
            .filter(quantity_on_hand__lte=F("reorder_level"))
            .annotate(shortfall=F("reorder_level") - F("quantity_on_hand"))
            .order_by("-shortfall", "name")
        )


# --------------------------------------------------------------------------------------
# Stock movements
# --------------------------------------------------------------------------------------
class StockMovementCreateView(LoginRequiredMixin, FormView):
    form_class = StockMovementForm
    template_name = "inventory/form.html"

    def get_product(self) -> Product:
        if not hasattr(self, "_product"):
            self._product = get_object_or_404(Product, pk=self.kwargs["pk"])
        return self._product

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        product = self.get_product()
        context["title"] = f"Record stock movement: {product}"
        context["subtitle"] = f"Quantity on hand: {product.quantity_on_hand}"
        context["cancel_url"] = product.get_absolute_url()
        return context

    def form_valid(self, form):
        product = self.get_product()
        try:
            movement = record_movement(
                product=product,
                movement_type=form.cleaned_data["movement_type"],
                quantity=form.cleaned_data["quantity"],
                user=self.request.user,
                note=form.cleaned_data["note"],
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Recorded {movement.get_movement_type_display().lower()} of {movement.quantity}; "
            f"{product.quantity_on_hand} now on hand.",
        )
        return redirect(product.get_absolute_url())
