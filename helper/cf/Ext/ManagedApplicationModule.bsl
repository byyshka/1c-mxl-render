// Runs a render job given in the /C startup parameter and closes the session.
// Code lives in the configuration, not in an external file: no unsafe-action warning.

Процедура ПриНачалеРаботыСистемы()
	
	Если ЗначениеЗаполнено(ПараметрЗапуска) Тогда
		MxlRenderServer.Сформировать(ПараметрЗапуска);
		ЗавершитьРаботуСистемы(Ложь);
	КонецЕсли;
	
КонецПроцедуры
