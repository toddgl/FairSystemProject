## South Wairarapa Rotary Fair System ##

The Martinborough Fair System is to be a web based application that provides the means to administer the Rotary managed fairs that are run over two days during February and March each year.  

### Motivation ###

The aim is to reduce the manual intervention that is required in the current combination of web / standalone applications currently used to administer annual fairs.

### Design Concepts ###

The basic model/database concepts are available in the docs/uml directory. Click on fhe Fair_UML.html file to view in a bowser.

### Build Status ###

The system has been opertional since the 2024 Fair and is hosted on a vultr VPS

### Framework Used ###

The system has been build using Django 4.2 and a Postgresql database.  
This web page provides a good overview on Django :
https://developer.mozilla.org/en-US/docs/Learn/Server-side/Django/Introduction

### Data Load ###

The Fairsystem data is held on a postgresql19 database which is backed up everyday at 2200hrs
