# fairs/views.py
import datetime
import os
import logging
import math
from django.core.exceptions import ObjectDoesNotExist
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Subquery, OuterRef
from django.db.models.aggregates import Count
from django.views.decorators.http import require_http_methods
from urllib.parse import urlencode
from django.template.response import TemplateResponse
from django.template.loader import get_template
from django.http import HttpResponseRedirect, HttpResponse, FileResponse, Http404, HttpResponseNotFound
from django.conf import settings
from django.contrib import messages
from django.template.loader import render_to_string
from weasyprint import HTML
from django.shortcuts import get_object_or_404,redirect, render
from django.urls import reverse_lazy, reverse
from collections import defaultdict
from django.db.models import Count, F, Q, Sum, Value, IntegerField, Window
from django.db.models.functions import Coalesce
from django.db import transaction
from django.contrib.auth import get_user_model
from django.views.generic import (
    CreateView,
    FormView,
    ListView,
    UpdateView,
    DeleteView,
)
from weasyprint.css.validation.descriptors import NOT_PRINT_MEDIA

from fairs.models import (
    Fair,
    Event,
    EventSite,
    Site,
    SiteAllocation,
    Location,
    Zone,
    ZoneMap,
    InventoryItem,
    InventoryItemFair,
    PowerBox,
    EventPower,
    SiteHistory,
)

from registration.models import (
    CommentType,
    StallRegistration,
    RegistrationComment,
    AdditionalSiteRequirement,
    FoodPrepEquipReq,
    PowerConnection,
    PowerConnectionType
)

from utils.site_allocation_tools import (
    site_allocations,
    site_allocation_emails,
    delete_unregistered_allocations
)
from utils.site_history_tools import populate_site_history

from utils.stallholder_history_tools import(
    update_site_history_is_half_size
)

from .forms import (
    FairDetailForm,
    FairCreateForm,
    EventCreateForm,
    EventDetailForm,
    SiteListFilterForm,
    SiteCreateForm,
    SiteDetailForm,
    SiteAllocationListFilterForm,
    SiteAllocationFilterForm,
    SiteAllocationCreateForm,
    SiteAllocationUpdateForm,
    StallHolderIDForm,
    LocationCreateForm,
    LocationUpdateForm,
    ZoneCreateForm,
    ZoneDetailForm,
    ZoneMapCreateForm,
    ZoneMapDetailForm,
    InventoryItemCreateForm,
    InventoryItemDetailForm,
    EventSiteDetailForm,
    EventSiteCreateForm,
    EventSiteListFilterForm,
    InventoryItemFairDetailForm,
    InventoryItemFairCreateForm,
    DashboardSiteFilterForm,
    PowerBoxCreateForm,
    PowerBoxUpdateDetailForm,
    EventPowerCreateForm,
    EventPowerUpdateDetailForm,
    DashboardRegistrationFilterForm,
    MessageFilterForm,
    MessageReplyForm,
    SiteHistoryFilerForm,
    SiteHistoryUpdateFilterForm,
    SiteAllocationFilerForm,
    PowerboxFilterForm,
    UpdateSiteHistoryForm,
)

from registration.forms import (
    CommentFilterForm,
)

from emails.forms import (
    CreateEmailForm
)

from emails.backend import (
    bulk_registration_emails
)

from .services.powerbox_service import (
    PowerboxReportService
)

from .services.message_dashboard_service import (
    MessageDashboardService
)


# Global Variables
current_year = datetime.datetime.now().year
current_month = datetime.datetime.now().month
next_year = current_year + 1
media_root = settings.MEDIA_ROOT
site_status_dict = {
    1: 'Available',
    2: 'Allocated',
    3: 'Pending',
    4: 'Booked',
    5: 'Unavailable',
    6: 'Archived'
}
db_logger = logging.getLogger('db')


def pagination_data(cards_per_page, filtered_data, request):
    """
    Refactored pagination code that is available to all views that included pagination
    It takes request, cards per page, and filtered_data and returns the page_list and page_range
    """
    paginator = Paginator(filtered_data, per_page=cards_per_page)
    page_number = request.GET.get('page', 1)
    page_range = paginator.get_elided_page_range(number=page_number)
    try:
        page_list = paginator.get_page(page_number)
    except PageNotAnInteger:
        # If page is not an integer deliver the first page
        page_list = paginator.page(1)
    except EmptyPage:
        # If page is out of range deliver last page of results
        page_list = paginator.get_page(paginator.num_pages)
    return page_list, page_range


class LocationCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a Location
    """
    permission_required = 'fairs.add_location'
    model = Location
    form_class = LocationCreateFormpowerbox_connections = StallRegistration.objects.filter(
    power_required=True,  # Only include stall registrations that require power
    site_allocation__event_site__site__powerbox__isnull=False  # Ensure sites have a powerbox
).values(
    'site_allocation__event_site__event__event_name',  # Group by event name
    'site_allocation__event_site__site__powerbox__power_box_name',  # Group by powerbox
    'site_allocation__event_site__site__powerbox__socket_count'  # Include total sockets for reference
).annotate(
    connected_sites=Count('id'),  # Count connected stall registrations
    free_sockets=F('site_allocation__event_site__site__powerbox__socket_count') - Count('id')  # Calculate free sockets
).order_by(
    'site_allocation__event_site__event__event_name',
    'site_allocation__event_site__site__powerbox__power_box_name'
)
    template_name = 'locations/location_create.html'
    success_url = reverse_lazy('fair:location-list')


class LocationListView(PermissionRequiredMixin, ListView):
    """
    List all locations
    """
    permission_required = "fairs.view_location"
    model = Location
    template_name = 'locations/location_list.html'
    queryset = Location.objects.all()


class LocationDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of Fair Locations
    """
    permission_required = 'fairs.change_location'
    model = Location
    form_class = LocationUpdateForm
    template_name = 'locations/location_detail.html'
    success_url = reverse_lazy('fair:location-list')


class FairCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a fair including recording who created it
    """
    permission_required = 'fairs.add_fair'
    model = Fair
    form_class = FairCreateForm
    template_name = 'fairs/fair_create.html'
    success_url = reverse_lazy('fair:fair-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(FairCreateView, self).get_initial(**kwargs)
        initial['fair_name'] = 'My Fair'
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(FairCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


class FairListView(PermissionRequiredMixin, ListView):
    """
    List all fairs in the system by created date
    """
    permission_required = 'fairs.view_fair'
    model = Fair
    template_name = 'fairs/fair_list.html'
    queryset = Fair.objects.all().order_by("-date_created")


class FairDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a fair
    """
    permission_required = 'fairs.change_fair'
    model = Fair
    form_class = FairDetailForm
    template_name = 'fairs/fair_detail.html'
    success_url = reverse_lazy('fair:fair-list')

    def get_context_data(self, **kwargs):
        context = super(FairDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['fair'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class EventCreateView(PermissionRequiredMixin, CreateView):
    """
    Create an Event including recording who created it
    """
    permission_required = 'fairs.add_event'
    model = Event
    form_class = EventCreateForm
    template_name = 'events/event_create.html'
    success_url = reverse_lazy('fair:event-list')

    def generate_event_sites(self, *args, **kwargs):
        """
        Create the event site relationship with the just created event and all sites
        """
        sites = Site.objects.filter(is_active=True) # Only create EventSite instances for sites that are active
        objs = [
            EventSite(
                event=self.object,
                site=site,
                site_status=1,
            )
            for site in sites
        ]
        EventSite.objects.bulk_create(objs)

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        self.generate_event_sites()
        # return HttpResponseRedirect(self.get_success_url())
        return super(EventCreateView, self).form_valid(form)

    def get_initial(self, *args, **kwargs):
        initial = super(EventCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(EventCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


class EventListView(PermissionRequiredMixin, ListView):
    """
    List all events in the system by created date
    """
    permission_required = 'fairs.view_event'
    model = Event
    template_name = 'events/event_list.html'
    queryset = Event.objects.all().order_by("-date_created")


class EventDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of an event
    """
    permission_required = 'fairs.change_event'
    model = Event
    form_class = EventDetailForm
    template_name = 'events/event_detail.html'
    success_url = reverse_lazy('fair:event-list')

    def get_context_data(self, **kwargs):
        context = super(EventDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['event'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class SiteListView(PermissionRequiredMixin, ListView):
    """
    List all sites in the system by created date
    """
    permission_required = 'fairs.view_site'
    model = Site
    template_name = 'sites/site_list.html'
    paginate_by = 12
    queryset = Site.objects.all().order_by("site_name")


@login_required
@permission_required('fairs.add_site', raise_exception=True)
@permission_required('fairs.change_site', raise_exception=True)
def site_listview(request):
    """
    List all the sites and provide filtered views based on dropdown filters for Zones and Site Sizes.
    """
    request.session['site'] = 'fairs:site-list'
    template_name = 'sites/site_list.html'
    cards_per_page = 9
    filterform = SiteListFilterForm(request.POST or None)

    # Retrieve filter parameters from session
    filter_params = request.session.get('site_filters', {})
    query_filters = {}

    # Populate query filters from session data
    if 'zone' in filter_params:
        query_filters['zone'] = Zone.objects.get(pk=filter_params['zone'])
    if 'site_size' in filter_params:
        query_filters['site_size'] = filter_params['site_size']

    # Filter sites
    filtered_data = Site.objects.filter(**query_filters).order_by("site_name")

    # Handle HTMX requests
    if request.htmx:
        template_name = 'sites/site_list_partial.html'
        if filterform.is_valid():
            zone = filterform.cleaned_data.get('zone')
            site_size = filterform.cleaned_data.get('site_size')

            # Update and save filters
            filter_params = {}
            if zone:
                filter_params['zone'] = zone.pk
            if site_size:
                filter_params['site_size'] = site_size.pk
            request.session['site_filters'] = filter_params

            # Rebuild query filters
            query_filters = {k: v for k, v in filter_params.items() if v}
            filtered_data = Site.objects.filter(**query_filters).order_by("site_name")

        page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
        return TemplateResponse(request, template_name, {
            'site_list': page_list,
            'page_range': page_range,
            'alert_mgr': generate_site_alert_message(query_filters.get('zone'), query_filters.get('site_size')),
        })

    # Handle initial page load
    page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
    return TemplateResponse(request, template_name, {
        'filterform': filterform,
        'site_list': page_list,
        'page_range': page_range,
        'alert_mgr': generate_site_alert_message(query_filters.get('zone'), query_filters.get('site_size')),
    })


def generate_site_alert_message(zone, site_size):
    """Generate an alert message based on the active filters."""
    parts = []
    if zone:
        parts.append(f"zone is {zone}")
    if site_size:
        parts.append(f"site size is {site_size}")
    return f"There are no sites where {' and '.join(parts)}" if parts else "There are no sites created yet."


class SiteDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a site
    """
    permission_required = 'fairs.change_site'
    model = Site
    form_class = SiteDetailForm
    template_name = 'sites/site_detail.html'
    success_url = reverse_lazy('fair:site-list')

    def get_context_data(self, **kwargs):
        context = super(SiteDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['site'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class SiteCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a Site including recording who created it
    """
    permission_required = 'fairs.add_site'
    model = Site
    form_class = SiteCreateForm
    template_name = 'sites/site_create.html'
    success_url = reverse_lazy('fair:site-list')

    def generate_event_sites(self, *args, **kwargs):
        """
        Create the event site relationship with the just created site and all future events
        """
        events = Event.currenteventfiltermgr.all()
        objs = [
            EventSite(
                event=event,
                site=self.object,
                site_status=1,
            )
            for event in events
        ]
        EventSite.objects.bulk_create(objs)

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        self.generate_event_sites()
        return super(SiteCreateView, self).form_valid(form)

    def get_initial(self, *args, **kwargs):
        initial = super(SiteCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(SiteCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


class ZoneListView(PermissionRequiredMixin, ListView):
    """
    List all zones in the system by created date
    """
    permission_required = 'fairs.view_zone'
    model = Site
    template_name = 'zones/zone_list.html'
    paginate_by = 12
    queryset = Zone.objects.all().order_by("zone_code")


class ZoneDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a zone
    """
    permission_required = 'fairs.change_zone'
    model = Zone
    form_class = ZoneDetailForm
    template_name = 'zones/zone_detail.html'
    success_url = reverse_lazy('fair:zone-list')

    def get_context_data(self, **kwargs):
        context = super(ZoneDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['zone'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class ZoneCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a Zone including recording who created it
    """
    permission_required = 'fairs.add_zone'
    model = Zone
    form_class = ZoneCreateForm
    template_name = 'zones/zone_create.html'
    success_url = reverse_lazy('fair:zone-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(ZoneCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(ZoneCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


class ZoneMapCreateView(PermissionRequiredMixin, CreateView):
    """
    Upload a Zone Map
    """
    permission_required = 'fairs.add_zone'
    model = ZoneMap
    form_class = ZoneMapCreateForm
    template_name = 'zones/zone_map_create.html'
    success_url = reverse_lazy('fair:zone-list')


class ZoneMapDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a zone map
    """
    permission_required = 'fairs.change_zone'
    model = ZoneMap
    form_class = ZoneMapDetailForm
    template_name = 'zones/zone_map_detail.html'
    success_url = reverse_lazy('fair:zone-list')

    def get_context_data(self, **kwargs):
        context = super(ZoneMapDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['zone'] = obj
        return context


def pdf_view(request, pk):
    """
    A function to return an uploaded media file for viewing and downloading. Used for Zone maps
    """
    try:
        zonemap = ZoneMap.objects.filter(zone=pk).latest('year')
    except ObjectDoesNotExist:
        return HttpResponseNotFound('<h1>Zonemap has not be loaded for this zone</h1>')
    pdf_path = os.path.join(settings.MEDIA_ROOT / str(zonemap.map_pdf))
    filename = os.path.basename(pdf_path)
    if os.path.exists(pdf_path):
        if settings.DEBUG:
            # In development, serve the file directly through Django
            with open(pdf_path, 'rb') as fh:
                response = HttpResponse(fh.read(), content_type="application/pdf")
                response['Content-Disposition'] = 'attachment; filename={}'.format(filename)
                return response
        else:
            # In production, let Nginx handle the file serving
            from django.utils.http import urlquote
            response = HttpResponse()
            response['Content-Type'] = 'application/pdf'
            response['X-Accel-Redirect'] = '/media/' + urlquote(str(zonemap.map_pdf))  # Let Nginx handle it
            response['Content-Disposition'] = 'attachment; filename={}'.format(filename)
            return response
    raise Http404


class InventoryItemListView(PermissionRequiredMixin, ListView):
    """
    List all inventory items in the system by created date
    """
    permission_required = 'fairs.view_inventoryitem'
    model = InventoryItem
    template_name = 'inventoryitems/inventoryitem_list.html'
    queryset = InventoryItem.objects.all().order_by("-date_created")


class InventoryItemDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of an inventory item
    """
    permission_required = 'fairs.change_inventoryitem'
    model = InventoryItem
    form_class = InventoryItemDetailForm
    template_name = 'inventoryitems/inventoryitem_detail.html'
    success_url = reverse_lazy('fair:inventoryitem-list')

    def get_context_data(self, **kwargs):
        context = super(InventoryItemDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['inventoryitem'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class InventoryItemCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a Zone including recording who created it
    """
    permission_required = 'fairs.add_inventoryitem'
    model = InventoryItem
    form_class = InventoryItemCreateForm
    template_name = 'inventoryitems/inventoryitem_create.html'
    success_url = reverse_lazy('fair:inventoryitem-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(InventoryItemCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(InventoryItemCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


@login_required
@permission_required('fairs.add_eventsite', raise_exception=True)
@permission_required('fairs.change_eventsite', raise_exception=True)
def event_site_listview(request):
    """
    List all the event sites and provide filtered views based on dropdown filters of events and zones.
    """
    cards_per_page = 6
    alert_message = 'There are no event sites created yet.'
    template_name = 'eventsites/eventsite_list.html'
    filterform = EventSiteListFilterForm(request.POST or None)
    form_purpose = filterform.data.get('form_purpose', '')

    # Initialize filter dictionary
    event_site_filter_dict = {}

    # Collect GET parameters for `site_status`
    site_status = request.GET.get('site_status', '')

    # Include `booking_status` in filters
    if site_status:
        event_site_filter_dict['site_status'] = site_status
        request.session['event_site_filter_dict'] = event_site_filter_dict

    # Check if a filter is being applied
    if request.htmx and form_purpose == 'filter':
        if filterform.is_valid():
            event = filterform.cleaned_data['event']
            zone = filterform.cleaned_data['zone']
            status = filterform.cleaned_data['site_status']

            # Build the filter dictionary
            if event:
                event_site_filter_dict['event'] = event.pk  # Store the primary key
            if zone:
                event_site_filter_dict['site__zone'] = zone.pk  # Store the primary key
            if status:
                event_site_filter_dict['site_status'] = status

            # Save the filter dictionary in the session
            request.session['event_site_filter_dict'] = event_site_filter_dict
        else:
            alert_message = 'Invalid filter form submission.'
            request.session['event_site_filter_dict'] = {}
    else:
        # Retrieve the filter dictionary from the session for pagination
        event_site_filter_dict = request.session.get('event_site_filter_dict', {})

        # Convert primary keys back to model instances for filter form prepopulation
        if 'event' in event_site_filter_dict:
            event_site_filter_dict['event'] = Event.objects.get(pk=event_site_filter_dict['event'])
        if 'site__zone' in event_site_filter_dict:
            event_site_filter_dict['site__zone'] = Zone.objects.get(pk=event_site_filter_dict['site__zone'])

    if request.POST.get('form_purpose') == 'clear_filters':
        request.session.pop('event_site_filter_dict', None)
        event_site_filter_dict = {}

    # Apply filters and order the data
    filtered_data = EventSite.eventsitecurrentmgr.filter(**event_site_filter_dict).order_by("site__site_name")

    # Handle pagination
    page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
    eventsite_list = page_list

    # Update the template if HTMX is used
    if request.htmx:
        template_name = 'eventsites/eventsite_list_partial.html'

    return TemplateResponse(request, template_name, {
        'filterform': filterform,
        'eventsite_list': eventsite_list,
        'page_range': page_range,
        'alert_mgr': alert_message,
    })


def pagination_data(cards_per_page, queryset, request):
    """
    Handles pagination of a queryset
    """
    paginator = Paginator(queryset, cards_per_page)  # Paginate with the specified number of items per page
    page_number = request.GET.get('page', 1)  # Get the current page number
    page_list = paginator.get_page(page_number)  # Get the paginated data for the current page

    try:
        page_obj = paginator.get_page(page_number)  # Get the paginated data for the current page
    except PageNotAnInteger:
        # If page is not an integer, deliver the first page
        page_obj = paginator.get_page(1)
    except EmptyPage:
        # If the page is out of range, deliver the last page
        page_obj = paginator.get_page(paginator.num_pages)

    page_range = list(paginator.get_elided_page_range(
        page_number,
        on_each_side=1,
        on_ends=2
    ))  # Custom range for pagination links

    return page_list, page_range


class EventSiteDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a site associated with an event
    """
    permission_required = 'fairs.change_eventsite'
    model = EventSite
    form_class = EventSiteDetailForm
    template_name = 'eventsites/eventsite_detail.html'
    success_url = reverse_lazy('fair:eventsite-list')

    def get_context_data(self, **kwargs):
        context = super(EventSiteDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['eventsite'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class EventSiteCreateView(PermissionRequiredMixin, CreateView):
    """
    Create an Event to Site relationship and its status
    """
    permission_required = 'fairs.add_eventsite'
    model = EventSite
    form_class = EventSiteCreateForm
    template_name = 'eventsites/eventsite_create.html'
    success_url = reverse_lazy('fair:eventsite-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(EventSiteCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(EventSiteCreateView, self).get_form_kwargs(*args, **kwargs)
        return kwargs


class InventoryItemFairListView(PermissionRequiredMixin, ListView):
    """
    List all inventory items associated with a fair order on inventory_item
    """
    permission_required = 'fairs.view_inventoryitemfair'
    model = InventoryItemFair
    template_name = 'inventoryitemfairs/inventoryitemfair_list.html'
    queryset = InventoryItemFair.currentinventoryitemfairmgr.order_by("inventory_item")


class InventoryItemFairDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of an inventory item associated with a fair
    """
    permission_required = 'fairs.change_inventoryitemfair'
    model = InventoryItemFair
    form_class = InventoryItemFairDetailForm
    template_name = 'inventoryitemfairs/inventoryitemfair_detail.html'
    success_url = reverse_lazy('fair:inventoryitemfair-list')

    def get_context_data(self, **kwargs):
        context = super(InventoryItemFairDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['inventoryitemfair'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class InventoryItemFairCreateView(PermissionRequiredMixin, CreateView):
    """
    Create an InventoryItem to Fair relationship and its price
    """
    permission_required = 'fairs.add_inventoryitemfair'
    model = InventoryItemFair
    form_class = InventoryItemFairCreateForm
    template_name = 'inventoryitemfairs/inventoryitemfair_create.html'
    success_url = reverse_lazy('fair:inventoryitemfair-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(InventoryItemFairCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(InventoryItemFairCreateView, self).get_form_kwargs(*args, **kwargs)
        return kwargs


def site_dashboard_view(request):
    """
    Populate the Site Dashboard with counts of the various site statuses
    """
    events = EventSite.eventsitecurrentmgr.all()
    filter_message = 'Showing unfiltered data - from all future fair events and sites in all the zones'

    if request.POST:
        form = DashboardSiteFilterForm(request.POST)
        if form.is_valid():
            event = form.cleaned_data['event']
            zone = form.cleaned_data['zone']
            site_size = form.cleaned_data['site_size']
            attr_event = 'event'
            attr_zone = 'site__zone'
            attr_site_size = 'site__site_size'
            if event and zone and site_size:
                filter_message = 'Showing filtered data where the event is ' + str(event) + 'zone is, ' + str(
                    zone) + ' and site size is a ' + str(site_size)
                filter_dict = {
                    attr_event: event,
                    attr_zone: zone,
                    attr_site_size: site_size
                }
            elif event and zone and not site_size:
                filter_message = 'Showing filtered data where the event is ' + str(event) + ' and zone is ' + str(zone)
                filter_dict = {
                    attr_event: event,
                    attr_zone: zone
                }
            elif event and site_size and not zone:
                filter_message = 'Showing filtered data where the event is ' + str(
                    event) + ' and site size is a ' + str(
                    site_size)
                filter_dict = {
                    attr_event: event,
                    attr_site_size: site_size
                }
            elif zone and site_size and not event:
                filter_message = 'Showing filtered data where the zone is ' + str(
                    zone) + ' and site size is a ' + str(
                    site_size)
                filter_dict = {
                    attr_zone: zone,
                    attr_site_size: site_size
                }
            elif event and not zone and not site_size:
                filter_message = 'Showing filtered data where the event is ' + str(event) + ' and  all zones'
                filter_dict = {
                    attr_event: event,
                }
            elif zone and not event and not site_size:
                filter_dict = {
                    attr_zone: zone
                }
                filter_message = 'Showing filtered data where the zone is ' + str(zone) + ' and all future events'
            elif site_size and not event and not site_size:
                filter_dict = {
                    attr_site_size: site_size
                }
                filter_message = 'Showing filtered data where the site size is ' + str(
                    site_size) + ' and all future events'
            else:
                filter_dict = {}
                filter_message = 'Showing unfiltered data - from all future fair events and sites in all the zones'

            total_counts = events.filter(**filter_dict).count()
            available_counts = EventSite.site_available.filter(**filter_dict).count()
            allocated_counts = EventSite.site_allocated.filter(**filter_dict).count()
            pending_counts = EventSite.site_pending.filter(**filter_dict).count()
            booked_counts = EventSite.site_booked.filter(**filter_dict).count()
            unavailable_counts = EventSite.site_unavailable.filter(**filter_dict).count()

    else:
        form = DashboardSiteFilterForm()
        total_counts = events.count()
        available_counts = EventSite.site_available.count()
        allocated_counts = EventSite.site_allocated.count()
        pending_counts = EventSite.site_pending.count()
        booked_counts = EventSite.site_booked.count()
        unavailable_counts = EventSite.site_unavailable.count()

    return TemplateResponse(request, 'dashboards/dashboard_sites.html', {
        'form': form,
        'filter': filter_message,
        'total_counts': total_counts,
        'available_counts': available_counts,
        'allocated_counts': allocated_counts,
        'pending_counts': pending_counts,
        'booked_counts': booked_counts,
        'unavailable_counts': unavailable_counts
    })


class PowerBoxCreateView(PermissionRequiredMixin, CreateView):
    """
    Create a Powerbox including recording who created it
    """
    permission_required = 'fairs.add_powerbox'
    model = PowerBox
    form_class = PowerBoxCreateForm
    template_name = 'powerboxes/powerbox_create.html'
    success_url = reverse_lazy('fair:powerbox-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.created_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(PowerBoxCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(PowerBoxCreateView, self).get_form_kwargs(*args, **kwargs)
        kwargs['created_by'] = self.request.user
        return kwargs


class PowerBoxDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a PowerBox
    """
    permission_required = 'fairs.change_powerbox'
    model = PowerBox
    form_class = PowerBoxUpdateDetailForm
    template_name = 'powerboxes/powerbox_detail.html'
    success_url = reverse_lazy('fair:powerbox-list')

    def get_context_data(self, **kwargs):
        context = super(PowerBoxDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['powerbox'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class PowerBoxListView(PermissionRequiredMixin, ListView):
    """
    List all power boxes used  in a fair
    """
    permission_required = 'fairs.view_powerbox'
    model = PowerBox
    template_name = 'powerboxes/powerbox_list.html'
    queryset = PowerBox.objects.all().order_by('power_box_name')


class EventPowerListView(PermissionRequiredMixin, ListView):
    """
    List all PowerBoxes associated with an event order on event
    """
    permission_required = 'fairs.view_eventpower'
    model = EventPower
    template_name = 'eventpower/eventpower_list.html'
    queryset = EventPower.objects.all().order_by("event")

class EventPowerDetailUpdateView(PermissionRequiredMixin, UpdateView):
    """
    Display an editable form of the details of a Powerbox associated with an event
    """
    permission_required = 'fairs.change_eventpower'
    model = EventPower
    form_class = EventPowerUpdateDetailForm
    template_name = 'eventpower/eventpower_detail.html'
    success_url = reverse_lazy('fair:eventpower-list')

    def get_context_data(self, **kwargs):
        context = super(EventPowerDetailUpdateView, self).get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['eventpower'] = obj
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


class EventPowerCreateView(PermissionRequiredMixin, CreateView):
    """
    Create an Event to PowerBox relationship and the power_load variable
    """
    permission_required = 'fairs.add_eventsite'
    model = EventPower
    form_class = EventPowerCreateForm
    template_name = 'eventpower/eventpower_create.html'
    success_url = reverse_lazy('fair:eventpower-list')

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self, *args, **kwargs):
        initial = super(EventPowerCreateView, self).get_initial(**kwargs)
        return initial

    def get_form_kwargs(self, *args, **kwargs):
        kwargs = super(EventPowerCreateView, self).get_form_kwargs(*args, **kwargs)
        return kwargs


def generate_alert_message(event, zone, stallholder, on_hold):
    """Generate the alert message based on filters."""
    parts = []
    if event:
        parts.append(f"event is {event}")
    if zone:
        parts.append(f"zone is {zone}")
    if stallholder:
        parts.append(f"stallholder is {stallholder}")
    if on_hold:
        parts.append("sites are on hold")
    return f"There are no sites allocated where {' and '.join(parts)}" if parts else "There are no sites allocated yet."

# Utility function to convert filter parameters for session storage
def build_filter_dict(event, zone, stallholder, on_hold):
    filter_dict = {}
    if event:
        filter_dict['event'] = event.pk  # Store primary key
    if zone:
        filter_dict['zone'] = zone.pk  # Store primary key
    if stallholder:
        filter_dict['stallholder'] = stallholder  # Stallholder is likely already serializable
    if on_hold is not None:
        filter_dict['on_hold'] = on_hold  # Boolean or integer
    return filter_dict


@login_required
@permission_required('fairs.add_siteallocation', raise_exception=True)
@permission_required('fairs.change_siteallocation', raise_exception=True)
def site_allocation_listview(request):
    """
    Populate the site allocation forms with filtered dropdowns based on stallholder filters.
    """
    # Reset session filters on initial page load
    if not request.htmx:  # Only clear filters on full page load
        request.session.pop('site_allocation_filters', None)

    request.session['siteallocation'] = 'fair:siteallocation-list'
    template_name = 'siteallocations/siteallocation_list.html'
    filterform = SiteAllocationListFilterForm(request.POST or None)
    cards_per_page = 6

    # Retrieve filters from session
    filter_params = request.session.get('site_allocation_filters', {})

    def build_query_filters(params):
        """Rebuild query filters based on session parameters."""
        filters = {}
        if 'event' in params:
            filters['event_site__event'] = Event.objects.get(pk=params['event'])
        if 'zone' in params:
            filters['event_site__site__zone'] = Zone.objects.get(pk=params['zone'])
        if 'stallholder' in params:
            filters['stallholder'] = params['stallholder']
        if 'on_hold' in params:
            filters['on_hold'] = params['on_hold']
        return filters

    query_filters = build_query_filters(filter_params)
    filtered_data = SiteAllocation.currentallocationsmgr.filter(**query_filters).order_by("event_site__site")

    # Generate an alert message if no results are found
    alert_message = (
        generate_alert_message(
            Event.objects.get(pk=filter_params['event']) if 'event' in filter_params else None,
            Zone.objects.get(pk=filter_params['zone']) if 'zone' in filter_params else None,
            filter_params.get('stallholder'),
            filter_params.get('on_hold'),
        )
        if not filtered_data.exists()
        else ""
    )

    if request.htmx:
        template_name = 'siteallocations/siteallocation_list_partial.html'

        # Handle stallholder or filter form submission
        stallholder_id = request.POST.get('selected_stallholder')
        if stallholder_id:
            filter_params['stallholder'] = stallholder_id
            request.session['site_allocation_filters'] = filter_params  # Save to session
            query_filters = build_query_filters(filter_params)  # Rebuild query filters
            filtered_data = SiteAllocation.currentallocationsmgr.filter(**query_filters).order_by("event_site__site")
            page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
            return TemplateResponse(request, template_name, {
                'allocation_list': page_list,
                'page_range': page_range,
                'alert_mgr': alert_message,
            })

        if request.POST.get('form_purpose') == 'filter':
            if filterform.is_valid():
                event = filterform.cleaned_data.get('event')
                zone = filterform.cleaned_data.get('zone')
                on_hold = filterform.cleaned_data.get('on_hold')

                # Build and save filters
                filter_params = build_filter_dict(event, zone, filter_params.get('stallholder'), on_hold)
                request.session['site_allocation_filters'] = filter_params

                query_filters = build_query_filters(filter_params)  # Rebuild query filters
                filtered_data = SiteAllocation.currentallocationsmgr.filter(**query_filters).order_by("event_site__site")

        page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
        return TemplateResponse(request, template_name, {
            'allocation_list': page_list,
            'page_range': page_range,
            'alert_mgr': alert_message,
        })

    # Handle initial page load
    page_list, page_range = pagination_data(cards_per_page, filtered_data, request)
    return TemplateResponse(request, template_name, {
        'filterform': filterform,
        'allocation_list': page_list,
        'page_range': page_range,
        'alert_mgr': alert_message,
    })

def stallholder_search(request):
    query = request.GET.get("q", "")
    selected_id = request.GET.get("selected", None)

    User = get_user_model()
    stallholders = User.objects.all()

    if query:
        stallholders = stallholders.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query)
        )

    html = render_to_string("siteallocations/partials/stallholder_options.html", {
        "stallholders": stallholders,
        "selected_stallholder_id": int(selected_id) if selected_id else None
    })
    return HttpResponse(html)


class SiteAllocationUpdateView(PermissionRequiredMixin, UpdateView):
    """
Update a Site Allocation including recording who created it
"""
    permission_required = 'fairs.change_siteallocation'
    model = SiteAllocation
    form_class = SiteAllocationUpdateForm
    template_name = 'siteallocations/siteallocation_update.html'
    success_url = reverse_lazy('fair:siteallocation-list')

    def get_context_data(self, **kwargs):
        #bcontext = super(SiteAllocationUpdateView, self).get_context_data(**kwargs)
        context = super().get_context_data(**kwargs)
        # Refresh the obj from the database in case the form validation changed it
        obj = self.get_object()
        context['obj'] = context['siteallocation'] = obj
        User = get_user_model()
        # Always include the selected user in the initial list so it's visible
        initial_stallholders = list(User.objects.filter(id=obj.stallholder_id))
        initial_stallholders += list(User.objects.exclude(id=obj.stallholder_id)[:19])

        context['initial_stallholders'] = initial_stallholders
        context['selected_stallholder_id'] = obj.stallholder_id
        return context

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.updated_by = self.request.user
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())


@login_required
@permission_required('fairs.add_siteallocation', raise_exception=True)
@permission_required('fairs.change_siteallocation', raise_exception=True)
def site_allocation_create(request):
    """
    Create a site allocation view with filters for events, zones and stallholders to reduce the listings for
    stallholders, event_sites and event _power.
    """

    filter_message = 'Showing unfiltered date of all events and zones'
    template_name = 'siteallocations/siteallocation_create.html'
    success_url = reverse_lazy('fair:siteallocation-list')
    request.session['create-siteallocation'] = 'fair:siteallocation-create'

    filterform = SiteAllocationFilterForm(request.POST or None)
    siteallocationform = SiteAllocationCreateForm(request.POST or None)
    if request.htmx:
        stallholder_id = request.POST.get('selected_stallholder')
        if stallholder_id:
            request.session['stallholder_id'] = stallholder_id
        else:
            stallholder_id = request.session.get('stallholder_id')
        siteallocationform.fields['event_site'].queryset = EventSite.site_available
        if filterform.is_valid():
            event = filterform.cleaned_data['event']
            zone = filterform.cleaned_data['zone']
            attr_zonesite = 'site__zone'
            attr_eventsite = 'event'
            if event and zone:
                filter_message = 'Showing filtered data where the event is  ' + str(event) + ' and zone is ' + str(
                    zone)
                event_filter_dict = {
                    attr_zonesite: zone,
                    attr_eventsite: event
                }
            elif event:
                filter_message = 'Showing filtered data where the event is  ' + str(event) + ' and all zones'
                event_filter_dict = {
                    attr_eventsite: event
                }
            elif zone:
                filter_message = 'Showing filtered data where the zone is  ' + str(zone) + ' and all events'
                event_filter_dict = {
                    attr_zonesite: zone
                }
            else:
                event_filter_dict = {}
                filter_message = 'Showing unfiltered data - of all current events and zones'
            siteallocationform.fields['event_site'].queryset = EventSite.site_available.filter(**event_filter_dict)
            if request.htmx:
                template_name = 'siteallocations/siteallocation_partial.html'
            return TemplateResponse(request, template_name, {
                'filterform': filterform,
                'siteallocationform': siteallocationform,
                'filter': filter_message,
            })
        if request.htmx:
            template_name = 'siteallocations/stallholder_partial.html'
        return TemplateResponse(request, template_name, {
            'filterform': filterform,
            'siteallocationform': siteallocationform,
            'filter': filter_message,
            'stallholder_id': stallholder_id,  # Pass it back if needed
        })
    elif request.method == 'POST':
        # Retrieve stallholder_id from session
        stallholder_id = request.session.get('stallholder_id')
        if stallholder_id and siteallocationform.is_valid():
            site_allocation = siteallocationform.save(commit=False)
            site_allocation.stallholder_id = stallholder_id
            site_allocation.site_status = 2
            site_allocation.created_by = request.user
            siteallocationform.save()
        else:
            db_logger.error('There was an error with saving the site allocation. ' + str(siteallocationform.errors.as_data()), extra={'custom_category': 'Site Allocations'})
        return HttpResponseRedirect(success_url)

    else:
        return TemplateResponse(request, template_name, {
            'filterform': filterform,
            'siteallocationform': siteallocationform,
            'filter': filter_message,
        })


def stallholder_select(request):
    """
    Capture the stallholder id passed from the Stallholder search app
    """
    template_name = 'siteallocations/stallholder_partial.html'

    stallholder_id = request.POST.get('selected_stallholder')
    form = StallHolderIDForm(initial={'stallholder_id': stallholder_id})
    return TemplateResponse(request, template_name, {
        'stallholderform': form
    })


@login_required
@permission_required('fairs.delete_siteallocation', raise_exception=True)
@require_http_methods(['DELETE'])
def siteallocation_delete_view(request, pk):
    """
    Remove a site allocation
    """
    template_name = 'siteallocations/siteallocation_list_partial.html'
    allocation = get_object_or_404(SiteAllocation, id=pk)
    eventsite = allocation.event_site
    eventsite.site_status = 1
    try:
        allocation.delete()
        eventsite.save()
    except Exception as e:  # It will catch other errors related to the delete call.
        db_logger.error('There was an error deleting the unregistered site allocation.' + e,
                        extra={'custom_category': 'Site Allocations'})
    allocation_list = SiteAllocation.currentallocationsmgr.all().order_by("event_site__site")
    if not allocation_list:
        alert_message = 'There are no sites allocated yet.'
    else:
        alert_message = ""
    paginator = Paginator(allocation_list, per_page=6)  # 6 allocations per page
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    return TemplateResponse(request, template_name, {
        'allocation_list': allocation_list,
        'page_obj': page_obj,
        'alert_mgr': alert_message,
    })


@login_required
@permission_required('fairs.view_siteallocation', raise_exception=True)
def stall_registration_dashboard_view(request):
    """
    Populate the Stall Application dashboard with counts of a selected group of Application statuses
    """
    stall_registrations = StallRegistration.objects.all()
    template_name = 'dashboards/dashboard_registrations.html'
    filter_message = 'Showing unfiltered data - from all current and future fairs and site sizes'
    createemailform = CreateEmailForm(request.POST or None)

    if request.POST:
        form = DashboardRegistrationFilterForm(request.POST)
        if form.is_valid():
            fair = form.cleaned_data['fair']
            site_size = form.cleaned_data['site_size']
            attr_fair = 'fair'
            attr_site_size = 'site_size'
            if fair and site_size:
                filter_message = 'Showing filtered data where the fair is ' + str(fair) + ' site size is ' + str(site_size)
                filter_dict = {
                    attr_fair: fair,
                    attr_site_size: site_size
                }
            elif fair and not site_size:
                filter_message = 'Showing filtered data where fair is ' + str(fair) + ' and all site sizes'
                filter_dict = {
                    attr_fair: fair,
                }
            elif site_size and not fair:
                filter_message = 'Showing filtered data where site size is ' + str(site_size) + ' and all fairs'
                filter_dict = {
                    attr_site_size: site_size
                }
            else:
                filter_dict = {}
                filter_message = 'Showing unfiltered data - from all current and future fairs and site sizes'

            total_counts = stall_registrations.filter(**filter_dict).count()
            selling_food_counts = StallRegistration.sellingfoodmgr.filter(**filter_dict).count()
            created_counts = StallRegistration.registrationcreatedmgr.filter(**filter_dict).count()
            submitted_counts = StallRegistration.registrationsubmittedmgr.filter(**filter_dict).count()
            invoiced_counts = StallRegistration.registrationinvoicedmgr.filter(**filter_dict).count()
            paid_counts = StallRegistration.registrationpaymentcomplemgr.filter(**filter_dict).count()
            booked_counts = StallRegistration.registrationbookedmgr.filter(**filter_dict).count()
            cancelled_counts = StallRegistration.registrationcancelledmgr.filter(**filter_dict).count()
            recently_created_counts = StallRegistration.registrationrecentcreatmgr.filter(**filter_dict).count()
            amended_counts = StallRegistration.registrationamendedmgr.filter(**filter_dict).count()
            waitlisted_counts = StallRegistration.registrationwaitlistedmgr.filter(**filter_dict).count()

        if 'invoicedbulkemail' in request.POST and createemailform.is_valid():
                status = 'Invoiced'
                subject_type = 'Invoicing'
                body = createemailform.cleaned_data['body']
                bulk_registration_emails(status, subject_type, body)
        if 'bookedbulkemail' in request.POST and createemailform.is_valid():
            status = 'Booked'
            subject_type = 'Booking Status'
            body = createemailform.cleaned_data['body']
            bulk_registration_emails(status, subject_type, body)
    else:
        form = DashboardRegistrationFilterForm()
        total_counts = stall_registrations.count()
        selling_food_counts = StallRegistration.sellingfoodmgr.count()
        created_counts = StallRegistration.registrationcreatedmgr.count()
        submitted_counts = StallRegistration.registrationsubmittedmgr.count()
        invoiced_counts = StallRegistration.registrationinvoicedmgr.count()
        paid_counts = StallRegistration.registrationpaymentcomplemgr.count()
        booked_counts = StallRegistration.registrationbookedmgr.count()
        cancelled_counts = StallRegistration.registrationcancelledmgr.count()
        recently_created_counts = StallRegistration.registrationrecentcreatmgr.count()
        amended_counts = StallRegistration.registrationamendedmgr.count()
        waitlisted_counts = StallRegistration.registrationwaitlistedmgr.count()

    return TemplateResponse(request, template_name, {
        'form': form,
        'filter': filter_message,
        'total_counts': total_counts,
        'selling_food_counts': selling_food_counts,
        'created_counts': created_counts,
        'submitted_counts': submitted_counts,
        'invoiced_counts': invoiced_counts,
        'paid_counts': paid_counts,
        'booked_counts': booked_counts,
        'cancelled_counts': cancelled_counts,
        'recently_created_counts': recently_created_counts,
        'amended_counts': amended_counts,
        'waitlisted_counts': waitlisted_counts,
        'createemailform': createemailform,
        'updated_today_counts': StallRegistration.count_updated_within('today'),
        'updated_week_counts' : StallRegistration.count_updated_within('week'),
        'updated_month_counts' : StallRegistration.count_updated_within('month'),
    })

@login_required
@permission_required('fairs.view_fair', raise_exception=True)
def setup_process_dashboard_view(request):
    """
    A dashboard that guides the convener through the steps to set up and initiate adn new fair
    """
    template_name = "dashboards/dashboard_management_process.html"

    # Status of site history records
    latest_history = SiteHistory.objects.latest('year')
    if int(latest_history.year) < current_year and current_month > 5:
        bgcolor1 = 'bg-danger'
    else:
        bgcolor1 = 'bg-success'

    #Status of site data
    latest_amended_site = Site.objects.filter(date_updated__isnull=False).latest('date_updated')
    if int(latest_amended_site.date_updated.year) < current_year and current_month > 5:
        bgcolor2 = 'bg-danger'
    else:
        bgcolor2 = 'bg-success'

    # Status of Fair Data
    current_fair = Fair.currentfairmgr.all().last()
    if current_fair:
        has_reached_activation_date = True
        if int(current_fair.fair_year) < current_year and current_month > 5:
            bgcolor3 = 'bg-danger'
        else:
            bgcolor3 = 'bg-success'
        latest_fair_name = current_fair.fair_name
    else:
        latest_fair_name =  None
        has_reached_activation_date = False
        bgcolor3 = 'bg-danger'

    # Status of Fair Events
    current_events = Event.currenteventfiltermgr.all()
    if current_events:
        if int(current_fair.fair_year) < current_year and current_month > 5:
            bgcolor4 = 'bg-danger'
        elif current_events:
            bgcolor4 = 'bg-success'
    else:
        bgcolor4 = 'bg-danger'

    # Status of Inventory Item Pricing
    current_pricing = InventoryItemFair.currentinventoryitemfairmgr.order_by("inventory_item")
    if current_pricing:
        bgcolor5 = 'bg-success'
        has_current_pricing = True
    else:
        has_current_pricing = False
        bgcolor5 = 'bg-danger'

    # Status of Site Allocations and running of siteallocation script
    current_siteallocations = SiteAllocation.currentallocationsmgr.all()
    if current_siteallocations:
        bgcolor6 = 'bg-success'
        has_current_siteallocations = True
    else:
        has_current_siteallocations = False
        bgcolor6 = 'bg-danger'


    # State of the email notification to existing stallholder that sites have been pre-allocated them
    if current_fair:
        if current_fair.allocation_email_date:
            bgcolor7 = 'bg-success'
            email_date = current_fair.allocation_email_date
        else:
            bgcolor7 = 'bg-danger'
            email_date = None
    else:
        bgcolor7 = 'bg-danger'
        email_date = None


    # Delete unregistered site allocations before the Fair is open to new registrations
    unregistered_allocations = SiteAllocation.currentallocationsmgr.filter(stall_registration__isnull=True, on_hold=False)
    count_unregistered_allocations = unregistered_allocations.count()
    registered_allocations = SiteAllocation.currentallocationsmgr.filter(stall_registration__isnull=False, on_hold=False)
    count_registered_allocations = registered_allocations.count()
    if unregistered_allocations:
        bgcolor8 = 'bg-danger'
    elif not current_fair:
        bgcolor8 = 'bg-danger'
    else:
        bgcolor8 = 'bg-success'

    # Check current fair stallregoistrations with matching sitehistory to
    # Get the current fair
    current_fair = Fair.currentfairmgr.first()
    current_fair_year = current_fair.fair_year

    # Count unique stallholder-site combinations for booked registrations in the current fair
    unique_site_registrations = SiteAllocation.objects.filter(
        stall_registration__booking_status='Booked',
        stall_registration__fair=current_fair
    ).values(
        'stall_registration__stallholder',  # Group by stallholder
        'event_site__site'                  # Group by site
    ).distinct().count()

    # count the number a site histories for the current year
    count_current_site_histories = SiteHistory.objects.filter(
        year=current_fair_year
    ).count()

    # Retrieve booked StallRegistrations for the current Fair
    booked_set = set(
        StallRegistration.objects.filter(
            booking_status='Booked',
            fair=current_fair
        ).values_list('stallholder_id', 'site_size_id')
    )

    # Retrieve SiteHistory entries for the current Fair
    site_history_set = set(
        SiteHistory.objects.filter(
            year=current_fair_year
        ).values_list('stallholder_id', 'site_id')
    )

    # Compare the sets
    match = count_current_site_histories == unique_site_registrations

    if match:
        bgcolor9 ='bg-success'
    else:
        bgcolor9 = 'bg-danger'

    if request.method == 'POST' and 'run_script' in request.POST:
        # call function
        site_allocations()
        # return user to required page
        return HttpResponseRedirect(reverse('fair:setup-dashboard'))
    elif request.method == 'POST' and 'create_emails' in request.POST:
        # call function
        site_allocation_emails()
        current_fair.allocation_email_date = datetime.datetime.now()
        current_fair.save()
        # return user to required page
        return HttpResponseRedirect(reverse('fair:setup-dashboard'))
    elif request.method == 'POST' and 'delete_allocations' in request.POST:
        # call function
        delete_unregistered_allocations()
        # return user to required page
        return HttpResponseRedirect(reverse('fair:setup-dashboard'))
    elif request.method == 'POST' and 'update_site_history' in request.POST:
        # call function
        populate_site_history()
        # return user to required page
        return HttpResponseRedirect(reverse('fair:setup-dashboard'))

    context = {
        'last_history_year': latest_history.year,
        'latest_amended_site': latest_amended_site.site_name,
        'date_latest_amended_site': latest_amended_site.date_updated,
        'latest_fair_name': latest_fair_name,
        'bgcolor1': bgcolor1,
        'bgcolor2': bgcolor2,
        'bgcolor3': bgcolor3,
        'bgcolor4': bgcolor4,
        'bgcolor5': bgcolor5,
        'bgcolor6': bgcolor6,
        'bgcolor7': bgcolor7,
        'bgcolor8': bgcolor8,
        'bgcolor9': bgcolor9,
        'current_events': current_events,
        'has_current_siteallocations': has_current_siteallocations,
        'has_current_pricing': has_current_pricing,
        'email_date': email_date,
        'unregistered_allocations': unregistered_allocations,
        'count_unregistered_allocations': count_unregistered_allocations,
        'count_registered_allocations': count_registered_allocations,
        'reached_activation_date': has_reached_activation_date,
        'unique_site_registrations': unique_site_registrations,
        'count_current_site_histories':count_current_site_histories
    }

    return TemplateResponse(request, template_name, context )


@login_required
@permission_required("fairs.view_fair", raise_exception=True)
def messages_dashboard_view(request):
    """
    Display the message dashboard and save convener replies.
    """
    current_fair = Fair.currentfairmgr.last()
    cards_per_page = 6

    template_name = (
        "dashboards/dashboard_messages_partial.html"
        if request.htmx
        else "dashboards/dashboard_messages.html"
    )

    # Filters are submitted using GET.
    filterform = MessageFilterForm(request.GET or None)

    fair = None
    selected_stallholder = None
    comment_type = None
    is_active = False
    is_done = False
    is_archived = False

    if filterform.is_valid():
        fair = filterform.cleaned_data["fair"]
        selected_stallholder = (
            filterform.cleaned_data["selected_stallholder"]
        )
        comment_type = filterform.cleaned_data["comment_type"]
        is_active = filterform.cleaned_data["is_active"]
        is_done = filterform.cleaned_data["is_done"]
        is_archived = filterform.cleaned_data["is_archived"]

    # Handle reply submissions before rendering the dashboard.
    reply_form = MessageReplyForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST":
        parent_id = request.POST.get("parent_id")

        parent_obj = (
            RegistrationComment.objects.filter(pk=parent_id).first()
            if parent_id
            else None
        )

        if not parent_obj:
            reply_form.add_error(
                None,
                "The original message could not be found. "
                "Please try again.",
            )

        elif reply_form.is_valid():
            reply_comment = reply_form.save(commit=False)

            reply_comment.comment_parent = parent_obj
            reply_comment.comment_type = parent_obj.comment_type
            reply_comment.created_by = request.user

            # Keep the reply associated with its parent message's fair.
            reply_comment.fair = parent_obj.fair

            reply_comment.save()

            messages.success(request, "Reply submitted successfully.")

            # Reset the form after saving.
            reply_form = MessageReplyForm()

    # Rebuild the dashboard using the existing service.
    filter_data = MessageDashboardService.get_filters(
        fair=fair,
        stallholder_id=selected_stallholder,
        comment_type=comment_type,
        current_fair=current_fair,
        is_active=is_active,
        is_done=is_done,
        is_archived=is_archived,
    )

    filterform = MessageFilterForm(
        initial={
            "fair": filter_data.selected_fair,
            "comment_type": filter_data.comment_type,
            "is_active": filter_data.is_active,
            "is_done": filter_data.is_done,
            "is_archived": filter_data.is_archived,
            "selected_stallholder": filter_data.selected_stallholder,
        }
    )

    queryset = MessageDashboardService.get_queryset(filter_data)

    message_list, page_range = pagination_data(
        cards_per_page,
        queryset,
        request,
    )

    return TemplateResponse(
        request,
        template_name,
        {
            "filterform": filterform,
            "reply_form": reply_form,
            "message_list": message_list,
            "page_range": page_range,
            "alert_message": filter_data.alert_message,
            "filter_message": filter_data.filter_message,
            "comment_type": filter_data.comment_type,
            "is_active": filter_data.is_active,
            "is_done": filter_data.is_done,
            "is_archived": filter_data.is_archived,
        },
    )

def handle_reply_submission(request, reply_form, comments, message_filter_form, template, current_fair):
    """
    Handles the submission of reply comments.
    """
    if reply_form.is_valid():
        parent_id = request.POST.get('parent_id')
        parent_obj = RegistrationComment.objects.filter(id=parent_id).first()

        if parent_obj:
            reply_comment = reply_form.save(commit=False)
            reply_comment.comment_parent = parent_obj
            reply_comment.comment_type = parent_obj.comment_type
            reply_comment.created_by = request.user
            reply_comment.fair = current_fair
            reply_comment.save()

    # Apply pagination
    cards_per_page = 6
    page_list, page_range = pagination_data(cards_per_page, comments, request)

    return TemplateResponse(request, template, {
        'messagefilterform': message_filter_form,
        'comments': comments,
        'replyform': MessageReplyForm(),  # Reset the form after submission
        'filter': "Reply submitted successfully",
        'page_obj': page_list,
        'page_range': page_range,
    })


def render_dashboard(request, template, comments, filter_form, reply_form, filter_message, cards_per_page):
    """
    Renders the dashboard with pagination and necessary context.
    """
    page_list, page_range = pagination_data(cards_per_page, comments, request)
    return TemplateResponse(request, template, {
        'messagefilterform': filter_form,
        'replyform': reply_form,
        'page_obj': page_list,
        'filter': filter_message,
    })


def set_message_to_done(request, pk):
    """
    Function called from the conveners messages page to set
    the is_done flag on the parent comments instance and its sibling replies
    """
    # set the is_done flag to false on the parent comment
    comment_parent = RegistrationComment.objects.get(pk=pk)
    comment_parent.is_done = True
    comment_parent.is_active = False
    comment_parent.save()
    # if there are replies set is_active flag on these to false also
    if RegistrationComment.objects.filter(comment_parent=pk).exists():
        replies = RegistrationComment.objects.filter(comment_parent=pk)
        for reply in replies:
            reply.is_done = True
            reply.is_active = False
            reply.save()

    return redirect_back(request)


def set_message_to_active(request, pk):
    """
    Function called from the conveners messages page to set
    the is_active flag on the parent comments instance and its sibling replies
    """
    # set the is_active flag to false on the parent comment
    comment_parent = RegistrationComment.objects.get(pk=pk)
    comment_parent.is_active = True
    comment_parent.is_done = False
    comment_parent.save()
    # if there are replies set is_active flag on these to false also
    if RegistrationComment.objects.filter(comment_parent=pk).exists():
        replies = RegistrationComment.objects.filter(comment_parent=pk)
        for reply in replies:
            reply.is_active = True
            reply.is_done = False
            reply.save()

    return redirect_back(request)


def stallholder_history_dashboard_view(request):
    """
    Populate the Stallholder History dashboard with site by year information
    """
    template = 'dashboards/dashboard_sitehistory_filter.html'
    site_filter_message = 'Select a Zone to see stall holder site history for a specific zone'
    stallholder_filter_message = 'Search for and select a stall holder to see their site allocation history'
    request.session['stallhistory'] = 'fair:history-dashboard'
    historyfilterform =  SiteHistoryFilerForm(request.POST or None)
    stallholder_histories_transposed = defaultdict(list)
    site_histories_transposed = defaultdict(list)
    if request.htmx:
        stallholder_id = request.POST.get('selected_stallholder')
        attr_stallholder = 'stallholder'
        if stallholder_id:
            stallholder = stallholder_id
            stallholder_filter_message = 'Showing site history for stallholder ID ' + str(stallholder)
            stallholder_filter_dict = {
                attr_stallholder: stallholder_id
            }
            stallholder_histories = SiteHistory.fouryearhistorymgr.all().filter(**stallholder_filter_dict)
            for stallholder_history in stallholder_histories:
                stallholder = stallholder_history.stallholder
                stallholder_histories_transposed[stallholder].append((
                    stallholder_history.year, stallholder_history.site, stallholder_history.is_half_size))
            template = 'dashboards/dashboard_stallholder_history.html'
            return TemplateResponse(request, template, {
                'stallholder_filter': stallholder_filter_message,
                'historyfilterform': historyfilterform,
                'stallholder_histories_transposed': dict(stallholder_histories_transposed),
            })

        if historyfilterform.is_valid():
            zone = historyfilterform.cleaned_data['zone']
            site_histories = SiteHistory.fouryearhistorymgr.all()

            if zone is not None:
                site_filter_message = (
                    f'Showing stallholder allocation histories for zone {zone}'
                )
                site_histories = site_histories.filter(site__zone=zone)
            else:
                site_filter_message = 'Showing stallholder allocation histories for all zones'

            for site_history in site_histories:
                site_histories_transposed[site_history.site].append(
                    (
                        site_history.year,
                        site_history.stallholder.id,
                        site_history.is_half_size,
                        site_history.stallholder.is_active,
                    )
                )
            return TemplateResponse(request,
                  'dashboards/dashboard_site_history.html',
                 {
                    'site_filter': site_filter_message,
                    'historyfilterform': historyfilterform,
                    'site_histories_transposed': dict(site_histories_transposed),
                }
            )
    return TemplateResponse(request, template, {
        'site_filter': site_filter_message,
        'stallholder_filter': stallholder_filter_message,
        'historyfilterform': historyfilterform,
        'stallholder_histories_transposed': dict(stallholder_histories_transposed),
        'site_histories_transposed': dict(site_histories_transposed),
    })


def get_event_power_for_site(eventsite):
    """
    Return the EventPower record for the site's PowerBox
    and event.
    """

    powerbox = eventsite.site.powerbox

    if not eventsite.site.has_power or not powerbox:
        return None

    event_power, created = EventPower.objects.get_or_create(
        event=eventsite.event,
        power_box=powerbox,
        defaults={
            "power_load": 0,
        },
    )

    return event_power


def stallregistration_siteallocation_view(request, id):
    """
    Function to set site allocation for a stall application.
    Called from the convener's stall registration list display.
    """
    stallregistration = get_object_or_404(StallRegistration, id=id)
    sitefilterform = SiteAllocationFilerForm(request.POST or None)
    additional_sites_required = AdditionalSiteRequirement.objects.filter(stall_registration=id)
    siteallocations = SiteAllocation.objects.filter(stall_registration=id)
    site_filter_message = 'Select a Zone to see available sites for allocation'

    if request.htmx:
        available_sites = EventSite.site_available.none()
        if sitefilterform.is_valid():
            zone = sitefilterform.cleaned_data.get('zone')
            event = sitefilterform.cleaned_data.get('event')
            site_size = sitefilterform.cleaned_data.get('site_size')
            has_power = sitefilterform.cleaned_data.get('has_power')

            # Constructing dynamic filter dictionary
            zone_filter_dict = {}

            if zone:
                zone_filter_dict["site__zone"] = zone.id

            if event:
                zone_filter_dict["event"] = event.id

            if site_size:
                zone_filter_dict["site__site_size"] = site_size.id

            if has_power:
                zone_filter_dict["site__has_power"] = True

            # Remove None values to avoid invalid queries
            zone_filter_dict = {k: v for k, v in zone_filter_dict.items() if v is not None}

            # Generate site filter message dynamically
            site_filter_message = f"Showing available sites that match your selection: {', '.join(filter(None, [str(zone), str(event), str(site_size), 'with power' if has_power else 'without power']))}"

            available_sites = EventSite.site_available.all().filter(**zone_filter_dict).order_by('site')

            powerbox_lookup = get_powerbox_free_sockets_by_event()

            # Ensure every powerbox/event combination appears, including
            # powerboxes with no existing connections.
            for es in available_sites:
                if es.site.has_power and es.site.powerbox:
                    pb = es.site.powerbox
                    key = (pb.id, es.event_id)

                    if key not in powerbox_lookup:
                        powerbox_lookup[key] = {
                            "powerbox": pb.power_box_name,

                            "fair_16a": {
                                "used": 0,
                                "free": pb.caravan_socket_16a,
                                "total": pb.caravan_socket_16a,
                            },

                            "fair_15a": {
                                "used": 0,
                                "free": pb.three_pin_15a,
                                "total": pb.three_pin_15a,
                            },

                            "fair_32a": {
                                "used": 0,
                                "free": int(pb.has_32a_5pin),
                                "total": int(pb.has_32a_5pin),
                            },
                        }

            # Attach availability information to each available site.
            for es in available_sites:
                if es.site.has_power and es.site.powerbox:
                    key = (es.site.powerbox_id, es.event_id)
                    es.powerbox_info = powerbox_lookup.get(key)
                else:
                    es.powerbox_info = None

        return TemplateResponse(request, 'stallregistrations/available_sites_partial.html', {
            'site_filter': site_filter_message,
            'sitefilterform': sitefilterform,
            'stallregistration': stallregistration,
            'siteallocations': siteallocations,
            'site_list': available_sites,
            'additional_sites_required': additional_sites_required
        })

    if request.method == 'POST':
        selected_sites = request.POST.getlist('eventsites')
        with transaction.atomic():
            for site_id in selected_sites:
                eventsite = get_object_or_404(EventSite, id=site_id)
                SiteAllocation.objects.create(
                    stallholder=stallregistration.stallholder,
                    stall_registration=stallregistration,
                    event_site=eventsite,
                    event_power=get_event_power_for_site(eventsite),
                    created_by=request.user,
                )
                eventsite.site_status = 2
                eventsite.save()

        return redirect(
            reverse('registration:stallregistration-list') + f'?stallholder={stallregistration.stallholder.id}')

    return TemplateResponse(request, 'stallregistrations/siteallocation_filter.html', {
        'site_filter': site_filter_message,
        'sitefilterform': sitefilterform,
        'stallregistration': stallregistration,
        'siteallocations': siteallocations,
        'additional_sites_required': additional_sites_required
    })


def stallregistration_detail_view(request, stallregistration_id):
    """
    Display the updated stallregistration after a siteallocation add, move or remove has occurred
    """
    siteallocations = SiteAllocation.objects.filter(stall_registration=stallregistration_id)
    try:
        stallregistration = StallRegistration.objects.get(pk=stallregistration_id)
    except stallregistration.DoesNotExist:
        return redirect('/')
    return render(request, 'stallregistration/stallregistration_detail.html', {
        'stallregistration': stallregistration,
        'siteallocations': siteallocations
    })


def stallregistration_move_cancel_view(request, id):
    """
    Function to cancel or move site allocation for a stall application.
    """
    template = 'stallregistrations/siteallocation_move_filter.html'
    stallregistration = get_object_or_404(StallRegistration, id=id)
    siteallocations = SiteAllocation.objects.filter(stall_registration=id)
    sitefilterform = SiteAllocationFilerForm(request.POST or None)
    site_filter_message = 'Select a Zone to see available sites for allocation'

    if request.htmx:
        if sitefilterform.is_valid():
            zone = sitefilterform.cleaned_data.get('zone')
            event = sitefilterform.cleaned_data.get('event')
            site_size = sitefilterform.cleaned_data.get('site_size')
            has_power = sitefilterform.cleaned_data.get('has_power')

            # Constructing dynamic filter dictionary
            zone_filter_dict = {
                "site__zone": zone.id if zone else None,
                "event": event.id if event else None,
                "site__site_size": site_size.id if site_size else None,
                "site__has_power": True if has_power else False
            }
            # Remove None values to avoid invalid queries
            zone_filter_dict = {k: v for k, v in zone_filter_dict.items() if v is not None}

            # Generate site filter message dynamically
            site_filter_message = f"Showing available sites that match your selection: {', '.join(filter(None, [str(zone), str(event), str(site_size), 'with power' if has_power else 'without power']))}"

            available_sites = EventSite.site_available.all().filter(**zone_filter_dict).order_by('site')

            powerbox_lookup = get_powerbox_free_sockets_by_event()

            # Ensure powerboxes with zero connections still appear in lookup
            for es in available_sites:
                if es.site.has_power and es.site.powerbox:
                    pb = es.site.powerbox
                    key = (pb.id, es.event_id)

                    # Insert default if missing (meaning 0 connected sites)
                    if key not in powerbox_lookup:
                        powerbox_lookup[key] = {
                            "powerbox": pb.power_box_name,

                            "fair_16a": {
                                "used": 0,
                                "free": pb.caravan_socket_16a or 0,
                                "total": pb.caravan_socket_16a or 0,
                            },

                            "fair_15a": {
                                "used": 0,
                                "free": pb.three_pin_15a or 0,
                                "total": pb.three_pin_15a or 0,
                            },

                            "fair_32a": {
                                "used": 0,
                                "free": int(bool(pb.has_32a_5pin)),
                                "total": int(bool(pb.has_32a_5pin)),
                            },
                        }

            # Annotate each site
            for es in available_sites:
                if es.site.has_power and es.site.powerbox:
                    key = (es.site.powerbox_id, es.event_id)
                    es.powerbox_info = powerbox_lookup.get(key)
                else:
                    es.powerbox_info = None

            return TemplateResponse(request, 'stallregistrations/available_move_sites_partial.html', {
                'site_filter': site_filter_message,
                'sitefilterform': sitefilterform,
                'stallregistration': stallregistration,
                'siteallocations': siteallocations,
                'site_list': available_sites
            })

    elif request.method == 'POST':
        cancelled_allocations = request.POST.getlist('currentsites') or request.POST.get('hidden', '').split(',')
        for allocation_id in filter(None, cancelled_allocations):
            siteallocation = get_object_or_404(SiteAllocation, id=allocation_id)
            eventsite = siteallocation.event_site
            siteallocation.delete()
            eventsite.site_status = 1  # Mark as available
            eventsite.save()

        if request.POST.getlist('eventsites'):
            with transaction.atomic():
                for site_id in request.POST.getlist('eventsites'):
                    eventsite = get_object_or_404(EventSite, id=site_id)
                    SiteAllocation.objects.create(
                        stallholder=stallregistration.stallholder,
                        stall_registration=stallregistration,
                        event_site=eventsite,
                        event_power=get_event_power_for_site(eventsite),
                        created_by=request.user,
                    )
                    eventsite.site_status = 2  # Mark as allocated
                    eventsite.save()

        return redirect(
            reverse('registration:stallregistration-list') + f'?stallholder={stallregistration.stallholder.id}')

    return TemplateResponse(request, template, {
        'site_filter': site_filter_message,
        'sitefilterform': sitefilterform,
        'stallregistration': stallregistration,
        'siteallocations': siteallocations
    })


def stallregistration_search_dashboard_view(request):
    """
    Search used to locate stall at a fair hased on vehicle registration, manager name, product description or stall description
    """
    template = 'dashboards/dashboard_stallregistration_search.html'
    stallregistration_filter_message = 'Search for and select a stallregistration to view'
    if request.htmx:
        stallregistration_id = request.POST.get('selected_stallregistration')
        attr_stallregistration = 'stallregistration'
        if stallregistration_id:
            stallregistration_filter_message = f'Showing stallregistration for Stallregistration ID {stallregistration_id}'
            stallregistration_filter_dict = {
                attr_stallregistration: stallregistration_id
            }
            stallregistration = StallRegistration.objects.get(id=stallregistration_id)
            template = 'dashboards/stallregistration_result_partial.html'
            return TemplateResponse(request, template, {
                'stallregistration_filter': stallregistration_filter_message,
                'stallregistration': stallregistration
            })
    else:
        stallregistration_filter_dict = {}


    return TemplateResponse(request, template, {
        'stallregistration_filter': stallregistration_filter_message
    })


def stallregistrations_without_power_view(request):
    # Query the data with required annotations
    stallregistrations = (StallRegistration.registrationcurrentmgr.fair_power()
        .filter(
            site_allocation__event_site__site__has_power=False
    ).annotate(
        site_name=F('site_allocation__event_site__site__site_name'),
        zone_name=F('site_allocation__event_site__site__zone__zone_name'),
        has_power=F('site_allocation__event_site__site__has_power')
    ).values(
        'id', 'stallholder__id', 'power_required', 'site_name', 'zone_name', 'has_power'
    ))
    # Pass data to the template
    context = {
        'stallregistrations': stallregistrations,
        'alert_mgr': "No stall registrations with missing power requirements were found." if not stallregistrations else ""
    }

    return render(request, 'dashboards/dashboard_sites_without_power.html', context)



def powerbox_connections_view(request):

    request.session['powerbox_stallregistration'] = (
        'fair:powerbox-stallregistration-list'
    )

    current_fair = Fair.currentfairmgr.last()

    if current_fair is None:
        return render(
            request,
            'dashboards/dashboard_powerbox_connection.html',
            {'powerbox_connections': []},
        )

    # Only current-fair registrations using Fair-supplied power.
    registrations = (
        StallRegistration.registrationcurrentmgr
        .fair_power()
        .filter(
            fair=current_fair,
            site_allocation__event_site__site__has_power=True,
            site_allocation__event_site__site__powerbox__isnull=False,
        )
        .distinct()
    )

    # --------------------------------------------------
    # Group registrations by PowerBox and Event
    # --------------------------------------------------

    powerbox_connections = (
        registrations
        .values(
            event_id=F(
                'site_allocation__event_site__event_id'
            ),
            event_name=F(
                'site_allocation__event_site__event__event_name'
            ),
            powerbox_id=F(
                'site_allocation__event_site__site__powerbox_id'
            ),
            power_box_name=F(
                'site_allocation__event_site__site__powerbox__power_box_name'
            ),
            socket_count=F(
                'site_allocation__event_site__site__powerbox__socket_count'
            ),
            caravan_capacity=F(
                'site_allocation__event_site__site__powerbox__caravan_socket_16a'
            ),
            three_pin_capacity=F(
                'site_allocation__event_site__site__powerbox__three_pin_15a'
            ),
            has_32a_5pin=F(
                'site_allocation__event_site__site__powerbox__has_32a_5pin'
            ),
            max_load=F(
                'site_allocation__event_site__site__powerbox__max_load'
            ),
        )
        .annotate(
            connected_sites=Count('pk', distinct=True),
        )
        .order_by('event_id', 'power_box_name')
    )

    # --------------------------------------------------
    # Aggregate PowerConnection records
    # Each connection is counted once per PowerBox/Event.
    # --------------------------------------------------

    power_connections = (
        PowerConnection.objects
        .filter(
            registration__in=registrations,
            connection_type__in=[
                'fair_16a',
                'fair_15a',
                'fair_32a_5pin',
            ],
            registration__site_allocation__event_site__site__has_power=True,
            registration__site_allocation__event_site__site__powerbox__isnull=False,
        )
        .values(
            'id',
            'connection_type',
            'approval_status',
            'quantity',
            'registration__site_allocation__event_site__event_id',
            'registration__site_allocation__event_site__site__powerbox_id',
        )
        .distinct()
    )

    connection_totals = {}
    counted_connections = set()

    for connection in power_connections:

        key = (
            connection[
                'registration__site_allocation__event_site__site__powerbox_id'
            ],
            connection[
                'registration__site_allocation__event_site__event_id'
            ],
        )

        connection_key = (
            connection['id'],
            key,
        )

        if connection_key in counted_connections:
            continue

        counted_connections.add(connection_key)

        connection_type = connection['connection_type']

        # Pending and declined 32A connections do not consume
        # the PowerBox's 32A outlet.
        if (
            connection_type == 'fair_32a_5pin'
            and connection['approval_status'] != 'approved'
        ):
            continue

        if key not in connection_totals:
            connection_totals[key] = {
                'used_caravan': 0,
                'used_three_pin': 0,
                'used_32a': 0,
            }

        if connection_type == 'fair_16a':
            connection_totals[key]['used_caravan'] += (
                connection['quantity']
            )

        elif connection_type == 'fair_15a':
            connection_totals[key]['used_three_pin'] += (
                connection['quantity']
            )

        elif connection_type == 'fair_32a_5pin':
            connection_totals[key]['used_32a'] += (
                connection['quantity']
            )

    # --------------------------------------------------
    # Aggregate food equipment electrical load
    # Include equipment_quantity.
    # Count each equipment request once per PowerBox/Event.
    # --------------------------------------------------

    equipment_requests = (
        FoodPrepEquipReq.objects
        .filter(
            food_registration__registration__site_allocation__event_site__site__has_power=True,
            food_registration__registration__site_allocation__event_site__site__powerbox__isnull=False,
        )
        .values(
            'id',
            'equipment_quantity',
            'food_prep_equipment__power_load_amps',
            'food_registration__registration__site_allocation__event_site__event_id',
            'food_registration__registration__site_allocation__event_site__site__powerbox_id',
        )
        .distinct()
    )

    equipment_loads = {}
    counted_equipment = set()

    for equipment in equipment_requests:

        key = (
            equipment[
                'food_registration__registration__site_allocation__event_site__site__powerbox_id'
            ],
            equipment[
                'food_registration__registration__site_allocation__event_site__event_id'
            ],
        )

        equipment_key = (
            equipment['id'],
            key,
        )

        if equipment_key in counted_equipment:
            continue

        counted_equipment.add(equipment_key)

        quantity = equipment['equipment_quantity'] or 0
        amps_per_item = (
            equipment['food_prep_equipment__power_load_amps'] or 0
        )

        equipment_loads[key] = (
            equipment_loads.get(key, 0)
            + (quantity * amps_per_item)
        )

    # --------------------------------------------------
    # Build final PowerBox report rows
    # --------------------------------------------------

    powerbox_connections_with_amps = []

    for powerbox in powerbox_connections:

        key = (
            powerbox['powerbox_id'],
            powerbox['event_id'],
        )

        totals = connection_totals.get(
            key,
            {
                'used_caravan': 0,
                'used_three_pin': 0,
                'used_32a': 0,
            },
        )

        used_caravan = totals['used_caravan']
        used_three_pin = totals['used_three_pin']
        used_32a = totals['used_32a']

        total_32a = (
            1 if powerbox['has_32a_5pin'] else 0
        )

        free_caravan = max(
            powerbox['caravan_capacity'] - used_caravan,
            0,
        )

        free_three_pin = max(
            powerbox['three_pin_capacity'] - used_three_pin,
            0,
        )

        free_32a = max(
            total_32a - used_32a,
            0,
        )

        used_sockets = used_caravan + used_three_pin

        free_sockets = max(
            powerbox['socket_count'] - used_sockets,
            0,
        )

        total_power_load_amps = math.ceil(
            equipment_loads.get(key, 0)
        )

        powerbox_connections_with_amps.append({
            **powerbox,

            'used_caravan': used_caravan,
            'free_caravan': free_caravan,

            'used_three_pin': used_three_pin,
            'free_three_pin': free_three_pin,

            'used_32a': used_32a,
            'free_32a': free_32a,
            'total_32a': total_32a,

            'used_sockets': used_sockets,
            'free_sockets': free_sockets,

            'total_power_load_amps': total_power_load_amps,
        })

    return render(
        request,
        'dashboards/dashboard_powerbox_connection.html',
        {
            'powerbox_connections': powerbox_connections_with_amps,
        },
    )


def generate_powerbox_alert_message(event, powerbox, stallholder):
    """
    Generate the alert message based on the filters
    """
    parts = []
    if event:
        parts.append(f'event is {event}')  # correct

    if powerbox:
        parts.append(f'powerbox is {powerbox}')
    if stallholder:
        parts.append(f'stallholder is {stallholder}')
    return f"There are no powerbox stallregistrations where {' and '.join(parts)}" if parts else "There are no powerbox stallregistrations yet."


def stallregistrations_by_powerbox_view(request):
    """
    Creates a list stallregistrations of powerboxes that can be filered by Stallholder, Event and Powerbox
    """
    # Reset session filters on full page load
    if not request.htmx:
        request.session.pop('powerbox_stallregistration_filters', None)
    cards_per_page = 10
    request.session['powerbox_stallregistration'] = 'fair:powerbox-stallregistration-list'
    template_name = 'powerboxes/powerbox_siteallocations_list.html'
    filterform = PowerboxFilterForm(request.POST or None)

    # Retrieve filters from session
    filter_params = request.session.get('powerbox_stallregistration_filters', {})

    def apply_filters(data, filters):
        """
        Apply filters to the list of dictionaries
        """
        if filters.get('eventid'):
            data = [item for item in data if item.get('site_allocation__event_site__event__id') == filters['eventid']]
        if filters.get('powerboxid'):
            data = [item for item in data if item.get('site_allocation__event_site__site__powerbox__id') == filters['powerboxid']]
        if filters.get('stallholderid'):
            data = [item for item in data if item.get('stallholderid') == int(filters['stallholderid'])]
        return data

    query_filters = {
        k: v
        for k, v in filter_params.items()
        if v
    }

    stallregistrations_by_powerbox = (
        PowerboxReportService.get_report_data()
    )

    filtered_data = (
        PowerboxReportService.apply_filters(
            stallregistrations_by_powerbox,
            query_filters
        )
    )

     # Apply filters
    filtered_data = PowerboxReportService.apply_filters(
        stallregistrations_by_powerbox,
        query_filters
    )

    if request.htmx:
        template_name = 'powerboxes/powerbox_siteallocations_list_partial.html'

        # Handle stallholder or filter form submission
        stallholder_id = request.POST.get('selected_stallholder')
        if stallholder_id:
            filter_params['stallholderid'] =stallholder_id
            request.session['powerbox_stallregistration_filters'] = filter_params # Save to session
            query_filters = {k: v for k, v in filter_params.items() if v}
            # Apply filters
            filtered_data = PowerboxReportService.apply_filters(
                stallregistrations_by_powerbox,
                query_filters
            )

        if request.POST.get('form_purpose') == 'filter':
            if filterform.is_valid():
                event = filterform.cleaned_data.get('event')
                powerbox = filterform.cleaned_data.get('powerbox')
                # Update and save filtere
                filter_params['eventid'] = event.pk if event else None
                filter_params['powerboxid'] = powerbox.pk if powerbox else None
                request.session['powerbox_stallregistration_filters'] = {k: v for k,v in filter_params.items() if v} # Remove mepty values

                query_filters = {k: v for k, v in filter_params.items() if v}
                # Apply filters
                filtered_data = PowerboxReportService.apply_filters(
                    stallregistrations_by_powerbox,
                    query_filters
                )

        page_list, page_range = pagination_data(cards_per_page, filtered_data, request)

        # Generate an alert message if no results are found
        alert_message = (
            generate_powerbox_alert_message(
                filter_params.get('eventid'),
                filter_params.get('powerboxid'),
                filter_params.get('stallholderid')
            )
            if not filtered_data
            else ""
        )

        return render(request, template_name, {
            'stallregistrations_by_powerbox': page_list,  # Paginated data
            'page_range': page_range,  # Custom page range
            'alert_mgr': alert_message
        })

    # Pagination
    page_list, page_range = pagination_data(cards_per_page, stallregistrations_by_powerbox, request)

    return render(request, template_name, {
        'filterform': filterform,
        'stallregistrations_by_powerbox': page_list,  # Paginated data
        'page_range': page_range,  # Custom page range
        'alert_mgr': "No stall registrations found for any powerbox." if not page_list.object_list else ""
    })


def load_site_history_update_form(request, id):
    '''
    Load the UpdateSiteHistoryForm prepopulated with the instance of the Stallholder site history
    '''
    site_history = get_object_or_404(SiteHistory, id=id)
    updateform = UpdateSiteHistoryForm(instance=site_history)
    return render(request, 'sitehistory/update_site_history_form.html', {'updateform': updateform, 'site_history_id': id})

def current_site_history_update_view(request):
    """
    Provides the current site histories for a specific stallholder
    """

    template_name = 'sitehistory/site_history_update.html'
    cards_per_page = 10

    # Reset session filters on full page load
    if not request.htmx:
        request.session.pop('site_history_update_filter', None)

    request.session['siteallocation'] = 'fair:siteallocation-list'

    # Retrieve filters from session
    filter_params = request.session.get('site_allocation_filters', {})

    # Session management for filters
    if "clear_filters" in request.GET:
        # Clear session filters when explicitly cleared
        request.session.pop('site_history_update_filters', None)
        return redirect('fair:site-history-update-list')

    # Initialise or retrieve session filter dict
    site_history_update_filter_dict = request.session.get('site_history_update_filter', {})

    # Initialize forms
    historyfilterform = SiteHistoryUpdateFilterForm(request.POST or None)
    updateform = UpdateSiteHistoryForm(request.POST or None)
    alert_message = "There are no Stallholder Site Histories selected yet."

    # HTMX specific logic
    if request.htmx:
        template_name = 'sitehistory/stallholder_site_history_list_partial.html'

        # Get stallholder from POST request
        stallholder_id = request.POST.get('selected_stallholder')

        # Always update the filter dictionary with stallholder_id if it exists
        if stallholder_id:
            site_history_update_filter_dict['stallholder'] = stallholder_id
            alert_message = f'There are no site histories for {stallholder_id}'

        # Apply additional filtering if the form is valid
        if historyfilterform.is_valid():
            zone = historyfilterform.cleaned_data['zone']
            if zone: # Ensure zone is not None before accessing its id
                site_history_update_filter_dict['site__zone'] = zone.id
                alert_message = f'Showing stallholder ID allocation histories for zone {zone}'

    # Save updated filters to session
    request.session['site_history_update_filter'] = site_history_update_filter_dict

    # Query filtered data
    stallholder_site_histories = SiteHistory.currentsitehistorymgr.filter(**site_history_update_filter_dict).order_by('site')

    # Apply pagination
    page_list, page_range = pagination_data(cards_per_page, stallholder_site_histories, request)

    # Prepare context and return response
    return TemplateResponse(request, template_name, {
        'historyfilterform': historyfilterform,
        'updateform': updateform,
        'page_obj': page_list,
        'page_range': page_range,
        'alert_mgr': alert_message,
    })


def update_site_history(request, id):
    """
    Conveners function to update an stallholder site history.
    """
    # Retrieve the payment history instance or return 404 if not found
    obj = get_object_or_404(SiteHistory, id=id)
    updateform = UpdateSiteHistoryForm(request.POST or None, instance=obj)
    context = {
        'updateform': updateform,
        'site_history_id': id
    }

    # Check if form is submitted and valid
    if request.method == 'POST':
        if updateform.is_valid():
            # Save the updated instance
            obj = updateform.save(commit=False)
            obj.is_valid = True  # Set additional attributes if necessary
            obj.save()
            # Render the success message HTML snippet
            context = {
                'alert_mgr': 'Stallholder site history updated successfully'
            }
            return redirect('fair:site-history-update-list')

        else:
            # Render the error message
            context = {
                'alert_mgr': 'Stallholder site history updated failed'
            }
            return render(request, "sitehistory/tallholder_site_history_list_partial.html", context)

    # If the request is GET, render the update form
    return render(request, "sitehistory/update_site_history_form.html", context)


def generate_powerbox_pdf(request):
    """
    Generate Powerbox Allocation PDF.
    """

    filter_params = request.session.get(
        "powerbox_stallregistration_filters",
        {}
    )

    query_filters = {
        k: v
        for k, v in filter_params.items()
        if v
    }

    report_data = (
        PowerboxReportService.get_report_data()
    )

    filtered_data = (
        PowerboxReportService.apply_filters(
            report_data,
            query_filters
        )
    )

    context = {
        "stallregistrations_by_powerbox": filtered_data
    }

    html_template = get_template(
        "powerboxes/powerbox_siteallocations_pdf.html"
    ).render(context)

    pdf_file = HTML(
        string=html_template,
        base_url=request.build_absolute_uri()
    ).write_pdf()

    response = HttpResponse(
        pdf_file,
        content_type="application/pdf"
    )

    response[
        "Content-Disposition"
    ] = 'inline; filename="powerbox_allocation.pdf"'

    return response


def powerbox_connections_pdf_view(request):
    """
    Generate the electrician Powerbox Connections PDF.

    Fair-supplied connections are counted from PowerConnection:
        fair_16a       = Caravan 16A
        fair_15a       = Three-pin 15A
        fair_32a_5pin  = 32A Five-pin (approved only)

    Generator connections do not consume Fair PowerBox sockets.
    """

    powerboxes = {}

    registrations = (
        StallRegistration.registrationcurrentmgr
        .filter(
            power_source="fair",
            site_allocation__event_site__site__has_power=True,
            site_allocation__event_site__site__powerbox__isnull=False,
        )
        .select_related("stallholder")
        .prefetch_related(
            "power_connections",
            "site_allocation__event_site__site__powerbox",
            "site_allocation__event_site__event",
        )
        .distinct()
    )

    # Track each connection once per PowerBox/event.
    counted_connections = set()

    for registration in registrations:

        for allocation in registration.site_allocation.all():

            event_site = allocation.event_site
            site = event_site.site
            powerbox = site.powerbox
            event = event_site.event

            if not site.has_power or not powerbox:
                continue

            key = (powerbox.id, event.id)

            if key not in powerboxes:
                powerboxes[key] = {
                    "powerbox_name": powerbox.power_box_name,
                    "event_name": event.event_name,
                    "powerbox_id": powerbox.id,
                    "event_id": event.id,

                    "connected_registration_ids": set(),
                    "allocated_site_names": set(),

                    "used_caravan": 0,
                    "used_three_pin": 0,
                    "used_32a": 0,

                    "total_caravan": powerbox.caravan_socket_16a,
                    "total_three_pin": powerbox.three_pin_15a,

                    # The 32A outlet is separate from the
                    # ordinary socket count.
                    "total_32a": (
                        1 if powerbox.has_32a_5pin else 0
                    ),

                    "total_sockets": powerbox.socket_count,
                    "max_load": powerbox.max_load,
                }

            data = powerboxes[key]

            data["connected_registration_ids"].add(
                registration.id
            )

            data["allocated_site_names"].add(str(site))

            for connection in registration.power_connections.all():

                connection_key = (connection.id, key)

                if connection_key in counted_connections:
                    continue

                counted_connections.add(connection_key)

                if connection.connection_type == "fair_16a":
                    data["used_caravan"] += connection.quantity

                elif connection.connection_type == "fair_15a":
                    data["used_three_pin"] += connection.quantity

                elif (
                    connection.connection_type == "fair_32a_5pin"
                    and connection.approval_status == "approved"
                ):
                    data["used_32a"] += connection.quantity

                # Generator and battery connections are ignored.

    # Prepare rows for the PDF.
    powerbox_connections_with_amps = []

    for data in powerboxes.values():

        free_caravan = max(
            data["total_caravan"] - data["used_caravan"],
            0,
        )

        free_three_pin = max(
            data["total_three_pin"] - data["used_three_pin"],
            0,
        )

        free_32a = max(
            data["total_32a"] - data["used_32a"],
            0,
        )

        free_sockets = max(
            data["total_sockets"]
            - data["used_caravan"]
            - data["used_three_pin"],
            0,
        )

        # Calculate total food preparation equipment load.
        total_power_load_amps = (
            FoodPrepEquipReq.objects
            .filter(
                food_registration__registration__site_allocation__event_site__site__powerbox_id=data["powerbox_id"],
                food_registration__registration__site_allocation__event_site__event_id=data["event_id"],
            )
            .aggregate(
                total_amps= Sum(
                    F("equipment_quantity")
                    * F("food_prep_equipment__power_load_amps")
                )
            )["total_amps"]
            or 0
        )

        total_power_load_amps = math.ceil(
            total_power_load_amps
        )

        powerbox_connections_with_amps.append({
            "powerbox_name": data["powerbox_name"],
            "event_name": data["event_name"],

            "connected_sites": len(
                data["connected_registration_ids"]
            ),

            "used_caravan": data["used_caravan"],
            "free_caravan": free_caravan,
            "total_caravan": data["total_caravan"],

            "used_three_pin": data["used_three_pin"],
            "free_three_pin": free_three_pin,
            "total_three_pin": data["total_three_pin"],

            "used_32a": data["used_32a"],
            "free_32a": free_32a,
            "total_32a": data["total_32a"],

            "free_sockets": free_sockets,
            "total_sockets": data["total_sockets"],

            "max_load": data["max_load"],

            "total_power_load_amps": total_power_load_amps,

            "allocated_site_name": ", ".join(
                sorted(data["allocated_site_names"])
            ),
        })

    powerbox_connections_with_amps.sort(
        key=lambda row: (
            row["powerbox_name"],
            row["event_name"],
        )
    )

    context = {
        "powerbox_connections": powerbox_connections_with_amps
    }

    html_template = get_template(
        "dashboards/powerbox_connections_pdf.html"
    ).render(context)

    pdf_file = HTML(
        string=html_template,
        base_url=request.build_absolute_uri(),
    ).write_pdf()

    response = HttpResponse(
        pdf_file,
        content_type="application/pdf",
    )

    response["Content-Disposition"] = (
        'inline; filename="powerbox_connections.pdf"'
    )

    return response


def get_powerbox_free_sockets_by_event():
    """
    Return available Fair-supplied power connections grouped
    by PowerBox and Event.

    16A and 15A usage is calculated from allocated sites.
    32A usage is calculated from approved connections assigned
    to the specific EventPower (PowerBox + Event).
    """

    current_fair_registrations = (
        StallRegistration.registrationcurrentmgr
        .filter(power_source="fair")
    )

    # --------------------------------------------------
    # Existing 16A and 15A calculations
    # --------------------------------------------------

    qs = (
        PowerConnection.objects
        .filter(
            registration__in=current_fair_registrations,
            registration__site_allocation__event_site__site__powerbox__isnull=False,
        )
        .values(
            "registration__site_allocation__event_site__event_id",
            "registration__site_allocation__event_site__site__powerbox_id",
            "registration__site_allocation__event_site__site__powerbox__power_box_name",
            "registration__site_allocation__event_site__site__powerbox__caravan_socket_16a",
            "registration__site_allocation__event_site__site__powerbox__three_pin_15a",
            "registration__site_allocation__event_site__site__powerbox__has_32a_5pin",
        )
        .annotate(
            caravan_used=Sum(
                "quantity",
                filter=Q(connection_type="fair_16a"),
            ),
            three_pin_used=Sum(
                "quantity",
                filter=Q(connection_type="fair_15a"),
            ),
        )
    )

    lookup = {}

    for row in qs:

        powerbox_id = row[
            "registration__site_allocation__event_site__site__powerbox_id"
        ]
        event_id = row[
            "registration__site_allocation__event_site__event_id"
        ]

        caravan_total = (
            row[
                "registration__site_allocation__event_site__site__powerbox__caravan_socket_16a"
            ] or 0
        )

        three_pin_total = (
            row[
                "registration__site_allocation__event_site__site__powerbox__three_pin_15a"
            ] or 0
        )

        five_pin_total = int(
            row[
                "registration__site_allocation__event_site__site__powerbox__has_32a_5pin"
            ]
        )

        caravan_used = row["caravan_used"] or 0
        three_pin_used = row["three_pin_used"] or 0

        lookup[(powerbox_id, event_id)] = {
            "powerbox": row[
                "registration__site_allocation__event_site__site__powerbox__power_box_name"
            ],
            "fair_16a": {
                "used": caravan_used,
                "total": caravan_total,
                "free": max(caravan_total - caravan_used, 0),
            },
            "fair_15a": {
                "used": three_pin_used,
                "total": three_pin_total,
                "free": max(three_pin_total - three_pin_used, 0),
            },
            "fair_32a": {
                "used": 0,
                "total": five_pin_total,
                "free": five_pin_total,
            },
        }

    # --------------------------------------------------
    # 32A usage: count approved connections against
    # their specifically assigned EventPower.
    # --------------------------------------------------

    five_pin_usage = (
        SiteAllocation.objects
        .filter(
            event_power__isnull=False,
            stall_registration__in=current_fair_registrations,
            stall_registration__power_connections__connection_type="fair_32a_5pin",
            stall_registration__power_connections__approval_status="approved",
            event_power__power_box__has_32a_5pin=True,
        )
        .values(
            "event_power__power_box_id",
            "event_power__event_id",
        )
        .annotate(
            used=Sum(
                "stall_registration__power_connections__quantity"
            )
        )
    )

    for row in five_pin_usage:

        key = (
            row["event_power__power_box_id"],
            row["event_power__event_id"],
        )

        if key in lookup:
            used = row["used"] or 0
            total = lookup[key]["fair_32a"]["total"]

            lookup[key]["fair_32a"] = {
                "used": used,
                "total": total,
                "free": max(total - used, 0),
            }

    return lookup


def redirect_back(request, fallback='fairs:messages-dashboard'):
    """
    Redirect to the referring page if available,
    otherwise use the supplied fallback URL name.
    """
    referer = request.META.get('HTTP_REFERER')

    if referer:
        return redirect(referer)

    return redirect(fallback)


@login_required
@permission_required('fairs.view_fair', raise_exception=True)
def site_availability_dashboard(request):
    """
    Dashboard showing available sites for the current Fair.

    Displays:
        - Available site counts by Zone
        - Site size and power availability summary
        - Available sites within each Zone
        - PowerBox connection availability
    """

    # --------------------------------------------------
    # Current Fair
    # --------------------------------------------------

    current_fair = Fair.currentfairmgr.first()

    if not current_fair:
        return TemplateResponse(
            request,
            {
                'current_fair': None,
                'zone_data': [],
                'total_available': 0,
                'total_zones': 0,
            }
        )

    # --------------------------------------------------
    # Available EventSites for the current Fair
    # --------------------------------------------------

    available_sites = (
        EventSite.site_available
        .filter(event__fair=current_fair)
        .select_related(
            'event',
            'site',
            'site__zone',
            'site__site_size',
            'site__powerbox',
        )
        .order_by(
            'site__zone__zone_name',
            'site__site_size',
            'site',
        )
    )

    # --------------------------------------------------
    # Get PowerBox availability
    # --------------------------------------------------

    powerbox_lookup = get_powerbox_free_sockets_by_event()

    # --------------------------------------------------
    # Group available sites by Zone
    # --------------------------------------------------

    zones = {}

    total_available = 0

    for eventsite in available_sites:

        site = eventsite.site
        zone = site.zone
        site_size = site.site_size

        zone_key = zone.pk

        if zone_key not in zones:
            zones[zone_key] = {
                'zone': zone,
                'sites': [],
                'summary': defaultdict(int),
                'site_sizes': {},
                'total': 0,
            }

        zone_data = zones[zone_key]

        # ----------------------------------------------
        # Summary counts
        # ----------------------------------------------

        size_key = site_size.pk

        zone_data['site_sizes'][size_key] = site_size

        summary_key = (size_key, site.has_power)

        zone_data['summary'][summary_key] += 1
        zone_data['total'] += 1

        total_available += 1

        # ----------------------------------------------
        # PowerBox availability
        # ----------------------------------------------

        eventsite.powerbox_info = None

        if site.has_power and site.powerbox_id:

            powerbox = site.powerbox

            key = (powerbox.pk, eventsite.event_id)

            # Include PowerBoxes even when no connections
            # currently exist for the event.

            if key not in powerbox_lookup:

                powerbox_lookup[key] = {
                    'powerbox': powerbox.power_box_name,

                    'fair_16a': {
                        'used': 0,
                        'free': powerbox.caravan_socket_16a,
                        'total': powerbox.caravan_socket_16a,
                    },

                    'fair_15a': {
                        'used': 0,
                        'free': powerbox.three_pin_15a,
                        'total': powerbox.three_pin_15a,
                    },

                    'fair_32a': {
                        'used': 0,
                        'free': int(powerbox.has_32a_5pin),
                        'total': int(powerbox.has_32a_5pin),
                    },
                }

            info = powerbox_lookup[key]

            # Ensure 32A is available in older helper results.
            info.setdefault(
                'fair_32a',
                {
                    'used': 0,
                    'free': int(powerbox.has_32a_5pin),
                    'total': int(powerbox.has_32a_5pin),
                }
            )

            eventsite.powerbox_info = info

        # ----------------------------------------------
        # Add site to Zone listing
        # ----------------------------------------------

        zone_data['sites'].append(eventsite)

    # --------------------------------------------------
    # Prepare summary rows for template
    # --------------------------------------------------

    zone_data_list = []

    for zone_data in zones.values():

        summary_rows = []

        # Show both power and non-power availability
        # for every site size, including zero counts.

        for size_key, site_size in sorted(
            zone_data['site_sizes'].items(),
            key=lambda item: str(item[1])
        ):

            for has_power in (True, False):

                count = zone_data['summary'].get(
                    (size_key, has_power),
                    0
                )

                summary_rows.append({
                    'site_size': site_size,
                    'has_power': has_power,
                    'count': count,
                })

        zone_data_list.append({
            'zone': zone_data['zone'],
            'sites': zone_data['sites'],
            'summary_rows': summary_rows,
            'total': zone_data['total'],
        })

    context = {
        'current_fair': current_fair,
        'zone_data': zone_data_list,
        'total_available': total_available,
        'total_zones': len(zone_data_list),
    }

    return TemplateResponse(
        request,
        'fairs/site_availability_dashboard.html',
        context
    )